#!/usr/bin/env python3
"""Generate an OWL 2 DL Turtle ontology from modular JSON-LD and composition JSON.

Scientific facts live in the JSON/JSON-LD source files. This program contains
conversion and validation logic, not particle/element facts.

Install: pip install -r requirements.txt
Run:     python generate_ontology.py
         python generate_ontology.py --output output/ontology.ttl
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from typing import Any

from rdflib import BNode, Graph, Literal, Namespace, URIRef, RDF, RDFS, OWL, XSD
from rdflib.collection import Collection
from rdflib.namespace import DCTERMS

HERE = Path(__file__).resolve().parent
MODULE_FILES = (
    "ontology.jsonld", "particles.jsonld", "elements.jsonld",
    "isotopes.jsonld", "nuclei.jsonld", "atoms.jsonld",
)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Required source file is missing: {path.name}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path.name}: {exc}") from exc


def load_source_graph(project_dir: Path) -> Graph:
    graph = Graph()
    for filename in MODULE_FILES:
        path = project_dir / filename
        if not path.is_file():
            raise ValueError(f"Required source module is missing: {filename}")
        graph.parse(path.as_posix(), format="json-ld")
    return graph


def local_name(resource: URIRef) -> str:
    value = str(resource)
    return value.rsplit("#", 1)[-1].rstrip("/").rsplit("/", 1)[-1]


def label_for(graph: Graph, resource: URIRef) -> str:
    for value in graph.objects(resource, RDFS.label):
        if getattr(value, "language", None) in (None, "en"):
            return str(value)
    return local_name(resource)


def validate_composition(data: Any) -> tuple[dict[str, dict[str, int]], list[dict[str, Any]]]:
    if not isinstance(data, dict) or not isinstance(data.get("compositions"), dict):
        raise ValueError("composition.json must contain a 'compositions' object.")
    compositions: dict[str, dict[str, int]] = {}
    for parent, constituents in data["compositions"].items():
        if not isinstance(parent, str) or not parent.strip() or not isinstance(constituents, dict) or not constituents:
            raise ValueError(f"Invalid composition entry for {parent!r}.")
        compositions[parent] = {}
        for constituent, quantity in constituents.items():
            if not isinstance(constituent, str) or not constituent.strip():
                raise ValueError(f"{parent}: constituent names must be non-empty strings.")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                raise ValueError(f"{parent}/{constituent}: quantity must be a positive integer.")
            compositions[parent][constituent] = quantity
    constraints = data.get("class_restrictions", [])
    if not isinstance(constraints, list):
        raise ValueError("'class_restrictions' must be a list.")
    for item in constraints:
        if not isinstance(item, dict) or not all(k in item for k in ("class", "property", "kind", "quantity", "filler")):
            raise ValueError(f"Invalid class restriction: {item!r}")
        if item["kind"] != "qualified_exact" or isinstance(item["quantity"], bool) or not isinstance(item["quantity"], int) or item["quantity"] < 0:
            raise ValueError(f"Unsupported or invalid class restriction: {item!r}")
    return compositions, constraints


def add_exact_qualified_cardinality(graph: Graph, subject_class: URIRef, property_iri: URIRef,
                                    quantity: int, filler_class: URIRef) -> None:
    restriction = BNode()
    graph.add((subject_class, RDFS.subClassOf, restriction))
    graph.add((restriction, RDF.type, OWL.Restriction))
    graph.add((restriction, OWL.onProperty, property_iri))
    graph.add((restriction, OWL.qualifiedCardinality, Literal(quantity, datatype=XSD.nonNegativeInteger)))
    graph.add((restriction, OWL.onClass, filler_class))


def find_asserted_class(graph: Graph, individual: URIRef) -> URIRef:
    candidates = [c for c in graph.objects(individual, RDF.type)
                  if isinstance(c, URIRef) and (c, RDF.type, OWL.Class) in graph
                  and c not in (OWL.Thing, OWL.Nothing, OWL.NamedIndividual)]
    if not candidates:
        raise ValueError(f"No declared class found for entity '{local_name(individual)}'.")
    return candidates[0]


def add_type_classes(graph: Graph, base: Namespace, compositions: dict[str, dict[str, int]],
                     class_constraints: list[dict[str, Any]], composition_property: URIRef,
                     species_suffix: str) -> tuple[int, int]:
    used_names = set(compositions)
    for values in compositions.values():
        used_names.update(values)
    type_classes: dict[str, URIRef] = {}
    for name in sorted(used_names):
        entity = base[name]
        if not any(graph.triples((entity, None, None))):
            raise ValueError(f"'{name}' is referenced in composition.json but is not defined in the JSON-LD source modules.")
        cls = base[f"{name}{species_suffix}"]
        if any(graph.triples((cls, None, None))):
            raise ValueError(f"Generated class IRI '{name}Type' already exists in source data.")
        parent = find_asserted_class(graph, entity)
        graph.add((cls, RDF.type, OWL.Class))
        graph.add((cls, RDFS.subClassOf, parent))
        graph.add((cls, RDFS.label, Literal(f"{label_for(graph, entity)} type", lang="en")))
        graph.add((cls, RDFS.comment, Literal(
            f"Class of entities represented by {label_for(graph, entity)}. Its composition is defined by OWL 2 DL restrictions generated from composition.json.", lang="en")))
        graph.add((entity, RDF.type, cls))
        type_classes[name] = cls

    # These are sibling species classes; disjointness makes qualified counts
    # for different constituent species logically distinguishable.
    ordered = [type_classes[n] for n in sorted(type_classes)]
    for i, left in enumerate(ordered):
        for right in ordered[i + 1:]:
            graph.add((left, OWL.disjointWith, right))

    restrictions = 0
    for parent_name, constituents in compositions.items():
        parent_class = type_classes[parent_name]
        filler_classes = []
        for constituent_name, quantity in constituents.items():
            filler = type_classes[constituent_name]
            filler_classes.append(filler)
            add_exact_qualified_cardinality(graph, parent_class, composition_property, quantity, filler)
            restrictions += 1
        # Close the list of allowed constituent species for this parent.
        union = BNode(); union_list = BNode()
        graph.add((union, RDF.type, OWL.Class))
        graph.add((union, OWL.unionOf, union_list))
        Collection(graph, union_list, filler_classes)
        only = BNode()
        graph.add((parent_class, RDFS.subClassOf, only))
        graph.add((only, RDF.type, OWL.Restriction))
        graph.add((only, OWL.onProperty, composition_property))
        graph.add((only, OWL.allValuesFrom, union))

    for item in class_constraints:
        cls = base[item["class"]]
        filler = base[item["filler"]]
        prop = base[item["property"]]
        if (cls, RDF.type, OWL.Class) not in graph:
            raise ValueError(f"Class restriction references undeclared class: {item['class']}")
        if (filler, RDF.type, OWL.Class) not in graph:
            raise ValueError(f"Class restriction references undeclared filler class: {item['filler']}")
        if (prop, RDF.type, OWL.ObjectProperty) not in graph:
            raise ValueError(f"Class restriction references undeclared object property: {item['property']}")
        add_exact_qualified_cardinality(graph, cls, prop, item["quantity"], filler)
        restrictions += 1
    return len(type_classes), restrictions


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a Turtle ontology from modular JSON-LD and JSON sources.")
    parser.add_argument("--source-dir", type=Path, default=HERE, help="Directory containing project.json and JSON source modules.")
    parser.add_argument("--composition", type=Path, default=None, help="Composition JSON (defaults to source-dir/composition.json).")
    parser.add_argument("--output", type=Path, default=Path("particle_element_ontology_owl2dl_v2.ttl"), help="Output Turtle file.")
    args = parser.parse_args()
    try:
        project = read_json(args.source_dir / "project.json")
        base_iri = project.get("base_iri")
        if not isinstance(base_iri, str) or not base_iri:
            raise ValueError("project.json must define a non-empty base_iri.")
        base = Namespace(base_iri)
        composition_path = args.composition or (args.source_dir / "composition.json")
        composition_data = read_json(composition_path)
        compositions, constraints = validate_composition(composition_data)
        graph = load_source_graph(args.source_dir)
        # Ensure generated vocabulary is declared in source data, not hardcoded here.
        composition_property_name = project.get("composition_property", "hasConstituent")
        composition_property = base[composition_property_name]
        if (composition_property, RDF.type, OWL.ObjectProperty) not in graph:
            raise ValueError(f"ontology.jsonld must declare :{composition_property_name} as an OWL object property.")
        type_count, restriction_count = add_type_classes(
            graph, base, compositions, constraints, composition_property,
            project.get("species_class_suffix", "Type"))

        ontology_iri = URIRef(project.get("ontology_iri", base_iri.rstrip('#')))
        graph.set((ontology_iri, OWL.versionInfo, Literal(project.get("version", "generated"))))
        graph.add((ontology_iri, RDFS.label, Literal(project.get("label", "Generated ontology"), lang="en")))
        graph.add((ontology_iri, RDFS.comment, Literal(project.get("description", "Generated from modular JSON sources."), lang="en")))
        graph.add((ontology_iri, RDFS.comment, Literal(
            "Composition quantities are represented by OWL 2 DL qualified-cardinality restrictions. No named constituent-occurrence individuals are generated.", lang="en")))

        args.output.parent.mkdir(parents=True, exist_ok=True)
        graph.bind("", base); graph.bind("owl", OWL); graph.bind("rdf", RDF)
        graph.bind("rdfs", RDFS); graph.bind("xsd", XSD); graph.bind("dcterms", DCTERMS)
        graph.serialize(destination=args.output.as_posix(), format="turtle")

        check = Graph(); check.parse(args.output.as_posix(), format="turtle")
        if not list(check.triples((None, RDF.type, OWL.Restriction))):
            raise RuntimeError("Generated output contains no OWL restrictions.")
        forbidden_names = {"ConstituentOccurrence", "hasConstituentOccurrence", "occurrenceOfParticle"}
        remnants = [t for t in check if any(isinstance(x, URIRef) and local_name(x) in forbidden_names for x in t)]
        if remnants:
            raise RuntimeError(f"Legacy occurrence-model vocabulary remains ({len(remnants)} triples).")
        print(f"Loaded source modules: {', '.join(MODULE_FILES)}")
        print(f"Composition source: {composition_path}")
        print(f"Generated: {args.output}")
        print(f"Species/type classes generated: {type_count}")
        print(f"Qualified cardinality restrictions generated: {restriction_count}")
        print(f"Named constituent-occurrence individuals: 0")
        print(f"RDF triples: {len(check)}")
        print("Turtle syntax validation: OK")
        print("Formal OWL 2 DL profile validation and reasoner consistency still need an OWL tool.")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
