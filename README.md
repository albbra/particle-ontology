# Particle and Chemical Element Ontology

The ontology describes selected elementary particles, composite particles, antiparticles, chemical elements, isotopes, nuclei and atoms. The structural particle hierarchy is separate from the fermionic/bosonic statistics classification.

## Source layout

All ontology content is maintained in `modules/` as Turtle (`.ttl`) files:

| File | Contents |
|---|---|
| `modules/ontology.ttl` | Ontology declaration, classes, hierarchy, properties, domains, ranges, disjointness and general logical axioms |
| `modules/particles.ttl` | Particle individuals and their data/object-property assertions |
| `modules/antiparticles.ttl` | Antiparticle individuals and counterpart relationships |
| `modules/elements.ttl` | Chemical element individuals |
| `modules/isotopes.ttl` | Isotope individuals and isotope/element relationships |
| `modules/nuclei.ttl` | Atomic nucleus individuals and proton/neutron numbers |
| `modules/atoms.ttl` | Atom individuals and their element/nucleus relationships |
| `modules/composition.ttl` | Named composition/type classes and OWL composition restrictions |

`project.json` contains build metadata only (ontology IRI, base IRI, project identifier and label). It is not a source representation of ontology content.

`generate_ontology.py` merges the eight Turtle modules into one complete ontology. The modules are source fragments and are not linked by `owl:imports`; use the combined output when you need the full ontology in Protégé or a reasoner.

## Setup

Python 3.10 or newer is recommended.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Windows Command Prompt

```bat
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
```

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Generate the complete ontology

Run from the project root:

```bash
python generate_ontology.py
```

This produces:

```text
particle_element_ontology_owl2dl_v2.ttl
```

Choose a different output path:

```bash
python generate_ontology.py --output output/particle_ontology.ttl
```

Choose a different project root or module directory:

```bash
python generate_ontology.py --source-dir path/to/project
python generate_ontology.py --source-dir path/to/project --modules-dir path/to/project/modules
```

## Editing the ontology

Edit the relevant `.ttl` file in `modules/`. The source files are normal Turtle and can be edited in any text editor with Turtle syntax highlighting. The file names separate the ontology by topic so that particle data, isotope data and schema axioms are easier to find.

For example, to add a particle individual, edit `modules/particles.ttl`:

```turtle
@prefix : <http://example.org/particle-element-ontology#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

:ExampleParticle a :Lepton ;
    rdfs:label "Example particle"@en ;
    :hasElectricCharge 0.0 ;
    :hasSpin 0.5 .
```

To edit the schema (classes, properties, domains, ranges or restrictions), use `modules/ontology.ttl`. To edit the composition of an existing type, edit the corresponding OWL restriction in `modules/composition.ttl`.

After editing, regenerate the combined ontology:

```bash
python generate_ontology.py
```

Then open `particle_element_ontology_owl2dl_v2.ttl` in Protégé for the full class hierarchy, inferred views and reasoner checks. Avoid editing the generated combined file as the source of truth: the next build overwrites it from `modules/`.

### Composition modelling

Composition is represented directly as OWL 2 DL class restrictions in `modules/composition.ttl`; no JSON composition file or code-generated ontology facts are required. For example, the `ProtonType` class has exactly two `UpQuarkType` constituents and exactly one `DownQuarkType` constituent. Its allowed constituent types are also closed to that set using `owl:allValuesFrom` with an `owl:unionOf` expression.

The general `Baryon`, `Antibaryon` and `Meson` restrictions remain in `modules/ontology.ttl`:

- A baryon has exactly three quark constituents.
- An antibaryon has exactly three antiquark constituents.
- A meson has exactly one quark and one antiquark constituent.

No named constituent-occurrence individuals are generated. The required constituents are expressed through OWL restrictions under open-world semantics.

## Model notes

### Structural hierarchy

The structural branch distinguishes `FundamentalParticle` from `CompositeParticle`. `Hadron` is a composite particle, with `Baryon`, `Antibaryon` and `Meson` below it. `Antibaryon` has `Hadron` as its structural parent; it is not also placed under `Antiparticle` in the class tree.

### Particle statistics

Fermionic versus bosonic statistics are a separate classification dimension. `ParticleStatistics` has the named individuals `Fermionic` and `Bosonic`, connected to particle classes through the functional object property `hasParticleStatistics`. Fundamental and composite particles can therefore receive the appropriate statistics without creating a second structural hierarchy.

### Antiparticles

`Antiparticle` is a subclass of `Particle` and is defined by the existence of an `isAntiparticleOf` relationship to another `Particle`. Antiparticle membership can therefore be inferred from counterpart links. `Antiquark` remains under `QuarkLikeParticle`, and `Antibaryon` remains under `Hadron`.

`isSelfConjugate` is a boolean attribute for particles identical to their own antiparticles. This is separate from `isAntiparticleOf`, which relates distinct particle/antiparticle individuals.

### Atom and nucleus relationship

`hasNucleus` is a subproperty of `hasConstituent`, so an atom's nucleus relationship is also treated as a constituent relationship.

## Validation

The generator:

- parses every required Turtle module;
- scopes blank nodes by source module before merging;
- checks that all required modules and the ontology declaration are present;
- reparses the combined Turtle output;
- checks key hierarchy, statistics, antiparticle, self-conjugacy and composition invariants;
- checks that composition/type classes are declared, used by individuals, and pairwise disjoint;
- checks that the legacy constituent-occurrence vocabulary is absent.

These are parsing and project-specific structural regression checks. They are **not** a formal OWL 2 DL profile validation or a DL reasoner consistency test. Run the OWL 2 DL profile check and a reasoner such as HermiT in Protégé before treating the ontology as formally validated.

Review scientific scope and reference values before academic use. This is an educational model, not an independent scientific validation of all data.

## License

- Ontology and documentation: Creative Commons
  Attribution 4.0 International (CC BY 4.0).
- Python source code: MIT License.

See the respective license files in the repository
for the full license terms.
