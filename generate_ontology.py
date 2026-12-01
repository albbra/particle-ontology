#!/usr/bin/env python3
"""Merge modular Turtle source files into the complete Particle OWL ontology.

All ontology facts and OWL axioms live in ``modules/*.ttl``.  This script
contains only loading, graph assembly, project metadata, and regression checks.

Install: pip install -r requirements.txt
Run:     python generate_ontology.py
         python generate_ontology.py --output output/particle_ontology.ttl
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from rdflib import BNode, Graph, Literal, Namespace, URIRef, RDF, RDFS, OWL, XSD
from rdflib.collection import Collection
from rdflib.namespace import DCTERMS

PROJECT_ROOT = Path(__file__).resolve().parent
MODULE_FILES = (
    "ontology.ttl",
    "particles.ttl",
    "antiparticles.ttl",
    "elements.ttl",
    "isotopes.ttl",
    "nuclei.ttl",
    "atoms.ttl",
    "composition.ttl",
)
FORBIDDEN_LOCAL_NAMES = frozenset(
    {"ConstituentOccurrence", "hasConstituentOccurrence", "occurrenceOfParticle"}
)


def read_project(path: Path) -> dict[str, Any]:
    """Load the small non-ontological build configuration."""
    try:
        project = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Project configuration is missing: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid project configuration JSON: {exc}") from exc
    if not isinstance(project, dict):
        raise ValueError("project.json must contain a JSON object.")
    return project


def local_name(resource: URIRef) -> str:
    """Return the fragment or final path segment of an IRI."""
    value = str(resource)
    return value.rsplit("#", 1)[-1].rstrip("/").rsplit("/", 1)[-1]


def _scoped_triples(module_graph: Graph, module_name: str):
    """Return triples with blank nodes scoped to this source module.

    RDF blank-node labels are local to a document. Prefixing their identifiers
    prevents accidental collisions when several Turtle files are merged.
    """
    blank_nodes = {
        term
        for triple in module_graph
        for term in (triple[0], triple[2])
        if isinstance(term, BNode)
    }
    mapping = {
        node: BNode(
            f"{Path(module_name).stem}_{hashlib.sha256(str(node).encode()).hexdigest()[:16]}"
        )
        for node in blank_nodes
    }

    def remap(term):
        return mapping.get(term, term) if isinstance(term, BNode) else term

    for subject, predicate, obj in module_graph:
        yield remap(subject), predicate, remap(obj)


def load_source_graph(modules_dir: Path) -> tuple[Graph, dict[str, int]]:
    """Parse and merge all modular Turtle files, keeping module blank nodes scoped."""
    merged = Graph()
    module_counts: dict[str, int] = {}
    for filename in MODULE_FILES:
        path = modules_dir / filename
        if not path.is_file():
            raise ValueError(f"Required Turtle source module is missing: {path}")
        parsed = Graph()
        try:
            parsed.parse(path.as_posix(), format="turtle")
        except Exception as exc:
            raise ValueError(f"Could not parse Turtle module {filename}: {exc}") from exc
        if len(parsed) == 0:
            raise ValueError(f"Turtle source module is empty: {filename}")
        before = len(merged)
        for triple in _scoped_triples(parsed, filename):
            merged.add(triple)
        module_counts[filename] = len(merged) - before
    return merged, module_counts


def _has_qualified_cardinality(
    graph: Graph,
    cls: URIRef,
    property_iri: URIRef,
    quantity: int,
    filler: URIRef,
) -> bool:
    for restriction in graph.objects(cls, RDFS.subClassOf):
        if (restriction, RDF.type, OWL.Restriction) not in graph:
            continue
        if (restriction, OWL.onProperty, property_iri) not in graph:
            continue
        if (restriction, OWL.onClass, filler) not in graph:
            continue
        for value in graph.objects(restriction, OWL.qualifiedCardinality):
            if value.toPython() == quantity:
                return True
    return False


def _has_all_values_from(
    graph: Graph, cls: URIRef, property_iri: URIRef, filler: URIRef
) -> bool:
    return any(
        (restriction, RDF.type, OWL.Restriction) in graph
        and (restriction, OWL.onProperty, property_iri) in graph
        and (restriction, OWL.allValuesFrom, filler) in graph
        for restriction in graph.objects(cls, RDFS.subClassOf)
    )


def _has_has_value_restriction(
    graph: Graph, cls: URIRef, property_iri: URIRef, value: URIRef
) -> bool:
    return any(
        (restriction, RDF.type, OWL.Restriction) in graph
        and (restriction, OWL.onProperty, property_iri) in graph
        and (restriction, OWL.hasValue, value) in graph
        for restriction in graph.objects(cls, RDFS.subClassOf)
    )


def _has_equivalent_some_values_from(
    graph: Graph, cls: URIRef, property_iri: URIRef, filler: URIRef
) -> bool:
    return any(
        (expression, RDF.type, OWL.Restriction) in graph
        and (expression, OWL.onProperty, property_iri) in graph
        and (expression, OWL.someValuesFrom, filler) in graph
        for expression in graph.objects(cls, OWL.equivalentClass)
    )


def verify_type_class_module(graph: Graph, base: Namespace) -> int:
    """Check the materialized composition/type classes in composition.ttl."""
    type_classes = sorted(
        (
            cls for cls in graph.subjects(RDF.type, OWL.Class)
            if isinstance(cls, URIRef) and local_name(cls).endswith("Type")
        ),
        key=str,
    )
    if not type_classes:
        raise RuntimeError("composition.ttl contains no generated *Type classes.")

    for type_class in type_classes:
        if not list(graph.subjects(RDF.type, type_class)):
            raise RuntimeError(
                f"Composition type class {local_name(type_class)} has no individual."
            )
        if not list(graph.objects(type_class, RDFS.subClassOf)):
            raise RuntimeError(
                f"Composition type class {local_name(type_class)} has no superclass or restriction."
            )

    # The composition module declares all of its named type classes pairwise disjoint.
    for index, left in enumerate(type_classes):
        for right in type_classes[index + 1:]:
            if (left, OWL.disjointWith, right) not in graph and (
                right, OWL.disjointWith, left
            ) not in graph:
                raise RuntimeError(
                    "Composition type classes must be pairwise disjoint: "
                    f"{local_name(left)} / {local_name(right)}."
                )
    return len(type_classes)


def verify_modeling_invariants(graph: Graph, base: Namespace) -> None:
    """Check the project's key hierarchy, statistics, antiparticle and composition axioms."""
    particle = base.Particle
    antiparticle = base.Antiparticle
    fundamental = base.FundamentalParticle
    composite = base.CompositeParticle
    quark = base.Quark
    antiquark = base.Antiquark
    quark_like = base.QuarkLikeParticle
    hadron = base.Hadron
    baryon = base.Baryon
    antibaryon = base.Antibaryon
    meson = base.Meson
    constituent = base.hasConstituent
    statistics_property = base.hasParticleStatistics
    fermionic = base.Fermionic
    bosonic = base.Bosonic

    required = [
        (antiparticle, RDFS.subClassOf, particle),
        (quark, RDFS.subClassOf, quark_like),
        (antiquark, RDFS.subClassOf, quark_like),
        (quark_like, RDFS.subClassOf, fundamental),
        (base.Lepton, RDFS.subClassOf, fundamental),
        (base.GaugeBoson, RDFS.subClassOf, fundamental),
        (base.ScalarBoson, RDFS.subClassOf, fundamental),
        (base.Hadron, RDFS.subClassOf, composite),
        (base.AtomicNucleus, RDFS.subClassOf, composite),
        (base.Atom, RDFS.subClassOf, composite),
        (base.Antiproton, RDF.type, antibaryon),
        (base.Antineutron, RDF.type, antibaryon),
        (base.Antiproton, base.isAntiparticleOf, base.Proton),
        (base.Antineutron, base.isAntiparticleOf, base.Neutron),
        (base.AntiMuon, RDF.type, base.Lepton),
        (base.AntiTau, RDF.type, base.Lepton),
        (base.AntiMuon, base.isAntiparticleOf, base.Muon),
        (base.AntiTau, base.isAntiparticleOf, base.Tau),
        (base.WPlusBoson, base.isAntiparticleOf, base.WMinusBoson),
        (base.hasNucleus, RDFS.subPropertyOf, constituent),
        (statistics_property, RDF.type, OWL.FunctionalProperty),
        (base.ParticleStatistics, RDF.type, OWL.Class),
        (fermionic, RDF.type, base.ParticleStatistics),
        (bosonic, RDF.type, base.ParticleStatistics),
        (fermionic, OWL.differentFrom, bosonic),
        (base.isSelfConjugate, RDF.type, OWL.DatatypeProperty),
        (base.isSelfConjugate, RDFS.range, XSD.boolean),
    ]
    missing = [triple for triple in required if triple not in graph]
    if missing:
        raise RuntimeError(f"Missing required modelling axiom(s): {missing!r}")

    if not (
        (quark, OWL.disjointWith, antiquark) in graph
        or (antiquark, OWL.disjointWith, quark) in graph
    ):
        raise RuntimeError("Quark and Antiquark must be declared disjoint.")

    if (antiparticle, RDFS.subClassOf, fundamental) in graph:
        raise RuntimeError("Antiparticle must not be restricted to FundamentalParticle.")
    if not _has_equivalent_some_values_from(
        graph, antiparticle, base.isAntiparticleOf, particle
    ):
        raise RuntimeError(
            "Antiparticle must be defined by an isAntiparticleOf relationship "
            "to another Particle."
        )
    if (antiquark, RDFS.subClassOf, antiparticle) in graph:
        raise RuntimeError("Antiquark must not be a second structural branch under Antiparticle.")
    if (antibaryon, RDFS.subClassOf, antiparticle) in graph:
        raise RuntimeError("Antibaryon must have Hadron as its structural parent only.")
    if (antibaryon, RDFS.subClassOf, hadron) not in graph:
        raise RuntimeError("Antibaryon must remain a subclass of Hadron.")

    # Fermionic/bosonic statistics are property values, not structural classes.
    for old_class in (base.Fermion, base.Boson):
        if (old_class, RDF.type, OWL.Class) in graph:
            raise RuntimeError(
                f"{local_name(old_class)} must not be a structural OWL class; "
                "use ParticleStatistics values instead."
            )
    for cls in (quark_like, base.Lepton, baryon, antibaryon):
        if not _has_has_value_restriction(graph, cls, statistics_property, fermionic):
            raise RuntimeError(f"{local_name(cls)} must have Fermionic statistics.")
    for cls in (meson, base.GaugeBoson, base.ScalarBoson):
        if not _has_has_value_restriction(graph, cls, statistics_property, bosonic):
            raise RuntimeError(f"{local_name(cls)} must have Bosonic statistics.")

    # Antiparticle membership is inferred from counterpart links, not asserted types.
    anti_individuals = (
        base.Positron, base.ElectronAntineutrino, base.MuonAntineutrino,
        base.TauAntineutrino, base.AntiUpQuark, base.AntiDownQuark,
        base.AntiStrangeQuark, base.AntiCharmQuark, base.AntiBottomQuark,
        base.AntiTopQuark, base.Antiproton, base.Antineutron, base.AntiMuon,
        base.AntiTau, base.WPlusBoson,
    )
    directly_typed = [
        individual for individual in anti_individuals
        if (individual, RDF.type, antiparticle) in graph
    ]
    if directly_typed:
        raise RuntimeError(
            "Antiparticle membership should be inferred from isAntiparticleOf, "
            f"not directly asserted: {directly_typed!r}"
        )

    for individual in (base.Photon, base.Gluon, base.Z0Boson, base.HiggsBoson):
        if not any(
            value.toPython() is True
            for value in graph.objects(individual, base.isSelfConjugate)
        ):
            raise RuntimeError(
                f"Missing true isSelfConjugate value for {local_name(individual)}."
            )

    if not _has_qualified_cardinality(graph, baryon, constituent, 3, quark):
        raise RuntimeError("Baryon must require exactly three Quark constituents.")
    if not _has_all_values_from(graph, baryon, constituent, quark):
        raise RuntimeError("Baryon constituents must be restricted to Quark.")
    if not _has_qualified_cardinality(graph, antibaryon, constituent, 3, antiquark):
        raise RuntimeError("Antibaryon must require exactly three Antiquark constituents.")
    if not _has_all_values_from(graph, antibaryon, constituent, antiquark):
        raise RuntimeError("Antibaryon constituents must be restricted to Antiquark.")
    if not _has_qualified_cardinality(graph, meson, constituent, 1, quark):
        raise RuntimeError("Meson must require exactly one Quark constituent.")
    if not _has_qualified_cardinality(graph, meson, constituent, 1, antiquark):
        raise RuntimeError("Meson must require exactly one Antiquark constituent.")

    union_found = False
    for restriction in graph.objects(meson, RDFS.subClassOf):
        if (restriction, RDF.type, OWL.Restriction) not in graph:
            continue
        if (restriction, OWL.onProperty, constituent) not in graph:
            continue
        for union_class in graph.objects(restriction, OWL.allValuesFrom):
            for list_head in graph.objects(union_class, OWL.unionOf):
                try:
                    members = set(Collection(graph, list_head))
                except Exception:
                    continue
                if members == {quark, antiquark}:
                    union_found = True
    if not union_found:
        raise RuntimeError("Meson constituents must be restricted to Quark or Antiquark.")


def verify_output(path: Path, base: Namespace) -> tuple[Graph, int]:
    """Reparse generated Turtle and run static regression checks."""
    check = Graph()
    check.parse(path.as_posix(), format="turtle")
    if not list(check.triples((None, RDF.type, OWL.Restriction))):
        raise RuntimeError("Generated output contains no OWL restrictions.")

    remnants = [
        triple for triple in check
        if any(
            isinstance(term, URIRef) and local_name(term) in FORBIDDEN_LOCAL_NAMES
            for term in triple
        )
    ]
    if remnants:
        raise RuntimeError(
            f"Legacy occurrence-model vocabulary remains ({len(remnants)} triples)."
        )

    ontology_subjects = list(check.subjects(RDF.type, OWL.Ontology))
    if len(ontology_subjects) != 1:
        raise RuntimeError(
            f"Expected exactly one owl:Ontology declaration; found {len(ontology_subjects)}."
        )
    verify_modeling_invariants(check, base)
    type_class_count = verify_type_class_module(check, base)
    return check, type_class_count


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Merge modular Turtle source files into the complete OWL ontology."
    )
    parser.add_argument(
        "--source-dir", type=Path, default=PROJECT_ROOT,
        help="Project root containing project.json and modules/.",
    )
    parser.add_argument(
        "--modules-dir", type=Path, default=None,
        help="Turtle module directory (defaults to SOURCE_DIR/modules).",
    )
    parser.add_argument(
        "--output", type=Path,
        default=Path("particle_element_ontology_owl2dl_v2.ttl"),
        help="Combined Turtle output file.",
    )
    return parser.parse_args()


def generate_ontology(source_dir: Path, modules_dir: Path, output_path: Path) -> None:
    project = read_project(source_dir / "project.json")
    base_iri = project.get("base_iri")
    if not isinstance(base_iri, str) or not base_iri:
        raise ValueError("project.json must define a non-empty base_iri.")
    base = Namespace(base_iri)

    graph, module_counts = load_source_graph(modules_dir)
    ontology_iri = URIRef(project.get("ontology_iri", base_iri.rstrip("#")))
    if (ontology_iri, RDF.type, OWL.Ontology) not in graph:
        raise ValueError("modules/ontology.ttl must declare the project's owl:Ontology IRI.")

    graph.set((ontology_iri, OWL.versionInfo, Literal(str(project.get("version", "2")))))
    graph.set((ontology_iri, RDFS.label, Literal(
        project.get("label", "Particle and Chemical Element Ontology"), lang="en"
    )))
    graph.bind("", base)
    graph.bind("owl", OWL)
    graph.bind("rdf", RDF)
    graph.bind("rdfs", RDFS)
    graph.bind("xsd", XSD)
    graph.bind("dcterms", DCTERMS)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    graph.serialize(destination=output_path.as_posix(), format="turtle")
    check, type_class_count = verify_output(output_path, base)

    print("Loaded Turtle modules:")
    for name in MODULE_FILES:
        print(f"  - {name}: {module_counts[name]} new triples")
    print(f"Generated: {output_path}")
    print(f"Project identifier: v{project.get('version', '2')}")
    print(f"Composition/type classes: {type_class_count}")
    print(f"OWL restrictions: {len(list(check.subjects(RDF.type, OWL.Restriction)))}")
    print(f"RDF triples: {len(check)}")
    print("Turtle reparse: passed")
    print("Structural and modeling regression checks: passed")
    print("Formal OWL 2 DL profile / reasoner checks: not run by this script")


def main() -> int:
    args = parse_args()
    modules_dir = args.modules_dir or (args.source_dir / "modules")
    try:
        generate_ontology(args.source_dir, modules_dir, args.output)
    except (ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=__import__("sys").stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
