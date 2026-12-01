#!/usr/bin/env python3
"""Generate an OWL 2 DL Turtle ontology from modular JSON-LD and composition JSON.

Scientific facts live in the JSON/JSON-LD source files. This program contains
only conversion and validation logic — not particle/element facts.

Pipeline (top to bottom of this file):

    1. Configuration        read project.json and composition.json
    2. Source graph         merge all modular JSON-LD files into one rdflib Graph
    3. Generation           create species type classes, add composition and
                            class-level restrictions, attach ontology metadata
    4. Verification         re-parse the Turtle output and sanity-check it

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

# ---------------------------------------------------------------------------
# MARK: Configuration constants
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent

#: JSON-LD modules that make up the source graph. They are merged into a
#: single graph, so order is irrelevant.
SOURCE_MODULES = (
    "ontology.jsonld",
    "particles.jsonld",
    "antiparticles.jsonld",
    "elements.jsonld",
    "isotopes.jsonld",
    "nuclei.jsonld",
    "atoms.jsonld",
)

#: Local names that must never appear in generated output. Kept as a
#: regression guard against reintroducing the legacy occurrence model.
FORBIDDEN_LOCAL_NAMES = frozenset(
    {"ConstituentOccurrence", "hasConstituentOccurrence", "occurrenceOfParticle"}
)


# ===========================================================================
# MARK: 1. JSON / RDF loading helpers
# ===========================================================================

def read_json(path: Path) -> Any:
    """Read and parse a JSON file, raising ValueError on any problem."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"Required source file is missing: {path.name}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path.name}: {exc}") from exc


def load_source_graph(source_dir: Path) -> Graph:
    """Merge all modular JSON-LD source files into one rdflib Graph."""
    graph = Graph()
    for filename in SOURCE_MODULES:
        path = source_dir / filename
        if not path.is_file():
            raise ValueError(f"Required source module is missing: {filename}")
        graph.parse(path.as_posix(), format="json-ld")
    return graph


# ===========================================================================
# MARK: 2. Small RDF helpers
# ===========================================================================

def local_name(resource: URIRef) -> str:
    """Return the local name of an IRI (fragment or final path segment)."""
    value = str(resource)
    return value.rsplit("#", 1)[-1].rstrip("/").rsplit("/", 1)[-1]


def label_for(graph: Graph, resource: URIRef) -> str:
    """Return the English rdfs:label of a resource, falling back to its local name."""
    for value in graph.objects(resource, RDFS.label):
        if getattr(value, "language", None) in (None, "en"):
            return str(value)
    return local_name(resource)


def find_asserted_classes(graph: Graph, individual: URIRef) -> list[URIRef]:
    """Return every declared named class asserted for an individual.

    An individual may have several asserted structural classifications. A
    generated type class preserves every declared class assertion rather than
    selecting whichever RDF type happens to be returned first by the graph.
    Cross-cutting classifications such as antiparticle status and statistics
    are represented with relationships/restrictions, not extra structural parents.
    """
    ignored = {OWL.Thing, OWL.Nothing, OWL.NamedIndividual}
    candidates = {
        cls
        for cls in graph.objects(individual, RDF.type)
        if isinstance(cls, URIRef)
        and (cls, RDF.type, OWL.Class) in graph
        and cls not in ignored
    }
    if not candidates:
        raise ValueError(
            f"No declared class found for entity '{local_name(individual)}'."
        )
    return sorted(candidates, key=str)


# ===========================================================================
# MARK: 3. OWL axiom builders
# ===========================================================================

def add_class(
    graph: Graph,
    cls: URIRef,
    *,
    superclass: URIRef | None = None,
    label: str | None = None,
    comment: str | None = None,
) -> None:
    """Declare an owl:Class with optional superclass, label and comment."""
    graph.add((cls, RDF.type, OWL.Class))
    if superclass is not None:
        graph.add((cls, RDFS.subClassOf, superclass))
    if label is not None:
        graph.add((cls, RDFS.label, Literal(label, lang="en")))
    if comment is not None:
        graph.add((cls, RDFS.comment, Literal(comment, lang="en")))


def add_pairwise_disjointness(graph: Graph, classes: list[URIRef]) -> None:
    """Add owl:disjointWith between every pair of the given classes."""
    for i, left in enumerate(classes):
        for right in classes[i + 1:]:
            graph.add((left, OWL.disjointWith, right))


def add_qualified_cardinality_restriction(
    graph: Graph,
    parent_class: URIRef,
    property_iri: URIRef,
    quantity: int,
    filler_class: URIRef,
) -> None:
    """Attach an exactly-`quantity`-`filler_class` OWL restriction to `parent_class`."""
    restriction = BNode()
    graph.add((parent_class, RDFS.subClassOf, restriction))
    graph.add((restriction, RDF.type, OWL.Restriction))
    graph.add((restriction, OWL.onProperty, property_iri))
    graph.add(
        (restriction,
         OWL.qualifiedCardinality,
         Literal(quantity, datatype=XSD.nonNegativeInteger)),
    )
    graph.add((restriction, OWL.onClass, filler_class))


def add_all_values_from_union_restriction(
    graph: Graph,
    parent_class: URIRef,
    property_iri: URIRef,
    filler_classes: list[URIRef],
) -> None:
    """Restrict `parent_class` so every `property_iri` filler is a member of
    the given `filler_classes` list (owl:allValuesFrom an owl:unionOf)."""
    union = BNode()
    members = BNode()
    graph.add((union, RDF.type, OWL.Class))
    graph.add((union, OWL.unionOf, members))
    Collection(graph, members, filler_classes)

    restriction = BNode()
    graph.add((parent_class, RDFS.subClassOf, restriction))
    graph.add((restriction, RDF.type, OWL.Restriction))
    graph.add((restriction, OWL.onProperty, property_iri))
    graph.add((restriction, OWL.allValuesFrom, union))


# ===========================================================================
# MARK 4. Composition validation
# ===========================================================================

def validate_composition(
    data: Any,
) -> tuple[dict[str, dict[str, int]], list[dict[str, Any]]]:
    """Validate a parsed composition.json payload.

    Returns ``(compositions, class_restrictions)``. Raises ValueError on any
    structural problem so that malformed data is caught before generation.
    """
    if not isinstance(data, dict) or not isinstance(data.get("compositions"), dict):
        raise ValueError("composition.json must contain a 'compositions' object.")

    compositions: dict[str, dict[str, int]] = {}
    for parent, constituents in data["compositions"].items():
        if (
            not isinstance(parent, str)
            or not parent.strip()
            or not isinstance(constituents, dict)
            or not constituents
        ):
            raise ValueError(f"Invalid composition entry for {parent!r}.")

        compositions[parent] = {}
        for constituent, quantity in constituents.items():
            if not isinstance(constituent, str) or not constituent.strip():
                raise ValueError(
                    f"{parent}: constituent names must be non-empty strings."
                )
            if (
                isinstance(quantity, bool)
                or not isinstance(quantity, int)
                or quantity < 1
            ):
                raise ValueError(
                    f"{parent}/{constituent}: quantity must be a positive integer."
                )
            compositions[parent][constituent] = quantity

    constraints = data.get("class_restrictions", [])
    if not isinstance(constraints, list):
        raise ValueError("'class_restrictions' must be a list.")

    required_keys = ("class", "property", "kind", "quantity", "filler")
    for item in constraints:
        if not isinstance(item, dict) or not all(k in item for k in required_keys):
            raise ValueError(f"Invalid class restriction: {item!r}")
        if (
            item["kind"] != "qualified_exact"
            or isinstance(item["quantity"], bool)
            or not isinstance(item["quantity"], int)
            or item["quantity"] < 0
        ):
            raise ValueError(f"Unsupported or invalid class restriction: {item!r}")

    return compositions, constraints


# ===========================================================================
# MARK: 5. Generation steps
# ===========================================================================

def create_type_classes(
    graph: Graph,
    base: Namespace,
    compositions: dict[str, dict[str, int]],
    suffix: str,
) -> dict[str, URIRef]:
    """Create one ``<Name><suffix>`` owl:Class per entity referenced in composition.

    Each generated class is a subclass of every class asserted for the entity,
    and the entity is asserted to be an instance of it. Returns the mapping
    ``name -> generated_class_iri``.
    """
    used_names: set[str] = set(compositions)
    for constituents in compositions.values():
        used_names.update(constituents)

    type_classes: dict[str, URIRef] = {}
    for name in sorted(used_names):
        entity = base[name]
        if not any(graph.triples((entity, None, None))):
            raise ValueError(
                f"'{name}' is referenced in composition.json but is not "
                f"defined in the JSON-LD source modules."
            )

        type_class = base[f"{name}{suffix}"]
        if any(graph.triples((type_class, None, None))):
            raise ValueError(
                f"Generated class IRI '{name}{suffix}' already exists in source data."
            )

        parents = find_asserted_classes(graph, entity)
        entity_label = label_for(graph, entity)
        add_class(
            graph,
            type_class,
            label=f"{entity_label} type",
            comment=(
                f"Class of entities represented by {entity_label}. "
                f"Its composition is defined by OWL 2 DL restrictions "
                f"generated from composition.json."
            ),
        )
        for parent in parents:
            graph.add((type_class, RDFS.subClassOf, parent))
        graph.add((entity, RDF.type, type_class))
        type_classes[name] = type_class

    return type_classes


def add_composition_restrictions(
    graph: Graph,
    type_classes: dict[str, URIRef],
    compositions: dict[str, dict[str, int]],
    composition_property: URIRef,
) -> int:
    """Add per-parent cardinality + allValuesFrom-union restrictions.

    Returns the number of ``qualifiedCardinality`` restrictions added (the
    allValuesFrom-union axioms are not counted).
    """
    count = 0
    for parent_name, constituents in compositions.items():
        parent_class = type_classes[parent_name]
        filler_classes: list[URIRef] = []

        for constituent_name, quantity in constituents.items():
            filler_class = type_classes[constituent_name]
            filler_classes.append(filler_class)
            add_qualified_cardinality_restriction(
                graph, parent_class, composition_property, quantity, filler_class
            )
            count += 1

        add_all_values_from_union_restriction(
            graph, parent_class, composition_property, filler_classes
        )

    return count


def add_class_restrictions(
    graph: Graph,
    base: Namespace,
    constraints: list[dict[str, Any]],
) -> int:
    """Add explicit class-level cardinality restrictions from composition.json.

    Returns the number of restrictions added.
    """
    count = 0
    for item in constraints:
        cls = base[item["class"]]
        prop = base[item["property"]]
        filler = base[item["filler"]]

        if (cls, RDF.type, OWL.Class) not in graph:
            raise ValueError(
                f"Class restriction references undeclared class: {item['class']}"
            )
        if (filler, RDF.type, OWL.Class) not in graph:
            raise ValueError(
                f"Class restriction references undeclared filler class: "
                f"{item['filler']}"
            )
        if (prop, RDF.type, OWL.ObjectProperty) not in graph:
            raise ValueError(
                f"Class restriction references undeclared object property: "
                f"{item['property']}"
            )

        add_qualified_cardinality_restriction(
            graph, cls, prop, item["quantity"], filler
        )
        count += 1

    return count


def add_ontology_metadata(
    graph: Graph,
    project: dict[str, Any],
    ontology_iri: URIRef,
) -> None:
    """Attach version, label and comments to the ontology IRI."""
    graph.set(
        (ontology_iri, OWL.versionInfo, Literal(project.get("version", "generated")))
    )
    graph.add(
        (ontology_iri,
         RDFS.label,
         Literal(project.get("label", "Generated ontology"), lang="en"))
    )
    graph.add(
        (ontology_iri,
         RDFS.comment,
         Literal(project.get("description", "Generated from modular JSON sources."),
                lang="en"))
    )
    graph.add(
        (ontology_iri,
         RDFS.comment,
         Literal(
             "Composition quantities are represented by OWL 2 DL "
             "qualified-cardinality restrictions. No named "
             "constituent-occurrence individuals are generated.",
             lang="en",
         ))
    )


# ===========================================================================
# MARK: 6. Output verification
# ===========================================================================

def _has_qualified_cardinality(
    graph: Graph,
    cls: URIRef,
    property_iri: URIRef,
    quantity: int,
    filler: URIRef,
) -> bool:
    """Return whether ``cls`` has the requested qualified exact cardinality."""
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
    graph: Graph,
    cls: URIRef,
    property_iri: URIRef,
    filler: URIRef,
) -> bool:
    """Return whether ``cls`` directly closes a property to ``filler``."""
    return any(
        (restriction, RDF.type, OWL.Restriction) in graph
        and (restriction, OWL.onProperty, property_iri) in graph
        and (restriction, OWL.allValuesFrom, filler) in graph
        for restriction in graph.objects(cls, RDFS.subClassOf)
    )


def _has_has_value_restriction(
    graph: Graph,
    cls: URIRef,
    property_iri: URIRef,
    value: URIRef,
) -> bool:
    """Return whether ``cls`` has an OWL hasValue restriction for a property."""
    return any(
        (restriction, RDF.type, OWL.Restriction) in graph
        and (restriction, OWL.onProperty, property_iri) in graph
        and (restriction, OWL.hasValue, value) in graph
        for restriction in graph.objects(cls, RDFS.subClassOf)
    )


def _has_equivalent_some_values_from(
    graph: Graph,
    cls: URIRef,
    property_iri: URIRef,
    filler: URIRef,
) -> bool:
    """Return whether ``cls`` is equivalent to an existential restriction."""
    return any(
        (expression, RDF.type, OWL.Restriction) in graph
        and (expression, OWL.onProperty, property_iri) in graph
        and (expression, OWL.someValuesFrom, filler) in graph
        for expression in graph.objects(cls, OWL.equivalentClass)
    )


def verify_modeling_invariants(graph: Graph, base: Namespace) -> None:
    """Check structural, antiparticle, composition and statistics invariants."""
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
        (antiproton := base.Antiproton, RDF.type, antibaryon),
        (antineutron := base.Antineutron, RDF.type, antibaryon),
        (antiproton, base.isAntiparticleOf, base.Proton),
        (antineutron, base.isAntiparticleOf, base.Neutron),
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
        raise RuntimeError(
            "Antiquark must remain in the structural QuarkLikeParticle hierarchy; "
            "antiparticle status is captured by isAntiparticleOf."
        )
    if (antibaryon, RDFS.subClassOf, antiparticle) in graph:
        raise RuntimeError(
            "Antibaryon must have one structural parent (Hadron); "
            "antiparticle status is captured by isAntiparticleOf."
        )
    if (antibaryon, RDFS.subClassOf, hadron) not in graph:
        raise RuntimeError("Antibaryon must remain a subclass of Hadron.")

    # Fermionic/bosonic statistics are property values, not a second structural
    # class hierarchy. Composite and fundamental particles can both have either.
    for old_class in (base.Fermion, base.Boson):
        if (old_class, RDF.type, OWL.Class) in graph:
            raise RuntimeError(
                f"{old_class.split('#')[-1]} must not be a structural OWL class; "
                "use ParticleStatistics values instead."
            )
    for cls in (quark_like, base.Lepton, baryon, antibaryon):
        if not _has_has_value_restriction(
            graph, cls, statistics_property, fermionic
        ):
            raise RuntimeError(
                f"{cls.split('#')[-1]} must have Fermionic particle statistics."
            )
    for cls in (meson, base.GaugeBoson, base.ScalarBoson):
        if not _has_has_value_restriction(
            graph, cls, statistics_property, bosonic
        ):
            raise RuntimeError(
                f"{cls.split('#')[-1]} must have Bosonic particle statistics."
            )

    # Antiparticle status is relationship-derived; no anti-individual should
    # need an extra asserted Antiparticle parent/type.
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

    # Self-conjugate examples are represented explicitly with a boolean flag.
    for individual in (base.Photon, base.Gluon, base.Z0Boson, base.HiggsBoson):
        if not any(
            value.toPython() is True
            for value in graph.objects(individual, base.isSelfConjugate)
        ):
            raise RuntimeError(
                f"Missing true isSelfConjugate value for {individual.split('#')[-1]}."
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

    # Verify the allValuesFrom filler is the union {Quark, Antiquark}.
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


def verify_output(path: Path, base: Namespace) -> Graph:
    """Re-parse the generated Turtle and run basic and modelling checks.

    Returns the reparsed graph. Raises RuntimeError on malformed output, a
    missing project invariant, or if the forbidden legacy vocabulary appears.
    """
    check = Graph()
    check.parse(path.as_posix(), format="turtle")

    if not list(check.triples((None, RDF.type, OWL.Restriction))):
        raise RuntimeError("Generated output contains no OWL restrictions.")

    remnants = [
        triple
        for triple in check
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
    if not ontology_subjects:
        raise RuntimeError("Generated output contains no owl:Ontology declaration.")
    verify_modeling_invariants(check, base)

    return check


# ===========================================================================
# MARK: 7. CLI
# ===========================================================================

def parse_args() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Generate a Turtle ontology from modular JSON-LD and JSON sources."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=PROJECT_ROOT,
        help="Directory containing project.json and JSON source modules.",
    )
    parser.add_argument(
        "--composition",
        type=Path,
        default=None,
        help="Composition JSON (defaults to source-dir/composition.json).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("particle_element_ontology_owl2dl_v2.ttl"),
        help="Output Turtle file.",
    )
    return parser.parse_args()


def generate_ontology(
    source_dir: Path,
    composition_path: Path,
    output_path: Path,
) -> None:
    """Run the full generation pipeline and write the resulting Turtle file."""
    # -- Stage 1: configuration -------------------------------------------
    project = read_json(source_dir / "project.json")
    base_iri = project.get("base_iri")
    if not isinstance(base_iri, str) or not base_iri:
        raise ValueError("project.json must define a non-empty base_iri.")
    base = Namespace(base_iri)

    composition_data = read_json(composition_path)
    compositions, constraints = validate_composition(composition_data)

    composition_property_name = project.get("composition_property", "hasConstituent")
    composition_property = base[composition_property_name]
    suffix = project.get("species_class_suffix", "Type")

    # -- Stage 2: source graph --------------------------------------------
    graph = load_source_graph(source_dir)

    if (composition_property, RDF.type, OWL.ObjectProperty) not in graph:
        raise ValueError(
            f"ontology.jsonld must declare :{composition_property_name} "
            f"as an OWL object property."
        )

    # -- Stage 3: generated axioms ----------------------------------------
    type_classes = create_type_classes(graph, base, compositions, suffix)
    add_pairwise_disjointness(graph, list(type_classes.values()))

    restriction_count = add_composition_restrictions(
        graph, type_classes, compositions, composition_property
    )
    restriction_count += add_class_restrictions(graph, base, constraints)

    ontology_iri = URIRef(project.get("ontology_iri", base_iri.rstrip("#")))
    add_ontology_metadata(graph, project, ontology_iri)

    # -- Stage 4: serialize and verify ------------------------------------
    output_path.parent.mkdir(parents=True, exist_ok=True)
    graph.bind("", base)
    graph.bind("owl", OWL)
    graph.bind("rdf", RDF)
    graph.bind("rdfs", RDFS)
    graph.bind("xsd", XSD)
    graph.bind("dcterms", DCTERMS)
    graph.serialize(destination=output_path.as_posix(), format="turtle")

    check = verify_output(output_path, base)

    print(f"Loaded source modules: {', '.join(SOURCE_MODULES)}")
    print(f"Composition source: {composition_path}")
    print(f"Generated: {output_path}")
    print(f"Species/type classes generated: {len(type_classes)}")
    print(f"Qualified cardinality restrictions generated: {restriction_count}")
    print("Named constituent-occurrence individuals: 0")
    print(f"RDF triples: {len(check)}")
    print("Turtle syntax validation: OK")
    print(
        "Formal OWL 2 DL profile validation and reasoner consistency "
        "still need an OWL tool."
    )


def main() -> int:
    """CLI entry point. Returns a process exit code."""
    args = parse_args()
    composition_path = args.composition or (args.source_dir / "composition.json")
    try:
        generate_ontology(args.source_dir, composition_path, args.output)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())