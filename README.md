# Particle and Chemical Element Ontology — Project v2

A modular, JSON/JSON-LD-driven project that generates a Turtle ontology using OWL constructs intended for the OWL 2 DL profile.

## Project contents

- `project.json` — ontology IRI, version, metadata and generator settings.
- `CHANGELOG.md` — summary of modelling and generator changes.
- `VALIDATION_REPORT.md` — checks performed on the regenerated example output and remaining validation limits.
- `ontology.jsonld` — ontology vocabulary: classes, class hierarchy, object/data properties, domains, ranges and logical schema axioms.
- `particles.jsonld` — particle individuals and their properties.
- `antiparticles.jsonld` — elementary and composite antiparticle individuals and their properties.
- `elements.jsonld` — chemical element individuals and properties.
- `isotopes.jsonld` — isotope individuals and properties.
- `nuclei.jsonld` — atomic nucleus individuals and properties.
- `atoms.jsonld` — atom individuals and properties.
- `composition.json` — composition quantities for named particle, nucleus and atom types.
- `generate_ontology.py` — generic conversion and validation logic.
- `requirements.txt` — Python dependencies.
- `.gitignore` — ignores virtual environments, caches and local build artifacts.
- `particle_element_ontology_owl2dl_v2.ttl` — generated example output.

Scientific facts and schema declarations are stored in the source data files rather than embedded as particle/element definitions in the Python generator.

## Setup with a virtual environment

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

## Generate the ontology

From the project root, with the virtual environment activated:

```bash
python generate_ontology.py
```

Choose another output path:

```bash
python generate_ontology.py --output output/particle_ontology.ttl
```

Use a different composition file:

```bash
python generate_ontology.py --composition path/to/composition.json
```

Use another source directory:

```bash
python generate_ontology.py --source-dir path/to/source_files
```

## Editing the source data

### Particle, antiparticle, element, isotope, nucleus and atom records

Edit the corresponding JSON-LD file. Each file contains JSON-LD nodes. Preserve the `@id` values' namespace and use classes/properties declared in `ontology.jsonld`.

### Composition

`composition.json` stores parent → constituent → quantity. For example:

```json
{
  "compositions": {
    "Proton": { "UpQuark": 2, "DownQuark": 1 },
    "Neutron": { "UpQuark": 1, "DownQuark": 2 }
  }
}
```

The generator creates corresponding `ProtonType` and `NeutronType` classes and expresses their compositions with OWL 2 DL qualified-cardinality restrictions. It also generates an `allValuesFrom` union restriction to limit the allowed constituent classes. The same mechanism represents antiproton and antineutron valence compositions.

General class-level particle definitions are maintained once in `ontology.jsonld`: a baryon has exactly three quark constituents, an antibaryon has exactly three antiquark constituents, and a meson has exactly one quark and one antiquark. These class restrictions are deliberately not repeated in `composition.json`.

No named `ConstituentOccurrence` individuals are generated. The required constituents are represented as anonymous logical fillers inferred under OWL's open-world semantics.

## Structural classification and particle statistics

The structural hierarchy distinguishes:

- `FundamentalParticle`: `QuarkLikeParticle`, `Lepton`, `GaugeBoson`, and `ScalarBoson`.
- `CompositeParticle`: `Hadron`, `AtomicNucleus`, and `Atom`.
- `Hadron`: `Baryon`, `Antibaryon`, and `Meson`.

Fermionic versus bosonic statistics are a separate classification dimension, not another structural class hierarchy. The `ParticleStatistics` class has two named values: `Fermionic` and `Bosonic`. The functional object property `hasParticleStatistics` connects particles to those values.

The schema assigns fermionic statistics to `QuarkLikeParticle`, `Lepton`, `Baryon`, and `Antibaryon`; it assigns bosonic statistics to `Meson`, `GaugeBoson`, and `ScalarBoson`. Thus both composite and fundamental particles can be classified by statistics without forcing all fermions or bosons under `FundamentalParticle`.

`hasParticleStatistics` is functional because a particle in this model has one statistics classification. `ParticleStatistics` is enumerated by the two declared values, which are explicitly different.

## Antiparticle modelling

`Antiparticle` is a subclass of `Particle` and is defined by the existence of an `isAntiparticleOf` relationship to another `Particle`. Antiparticle membership is therefore inferred from counterpart links; the anti-particle individuals do not need an additional asserted `Antiparticle` type.

The structural hierarchy stays separate: `Antibaryon` is under `Hadron`, and `Antiquark` is under `QuarkLikeParticle`. Examples include antiproton/proton, antineutron/neutron, positron/electron, antimuon/muon, antitau/tau, antiquark/quark pairs, antineutrino/neutrino pairs, and the W⁺/W⁻ pair.

`isSelfConjugate` is a boolean attribute for particles identical to their own antiparticles. The supplied examples flag photon, gluon, Z boson, and Higgs boson as self-conjugate. This is separate from the directed `isAntiparticleOf` relation between distinct individuals.

`hasNucleus` is a subproperty of `hasConstituent`, so an atom's explicit nucleus relationship is also treated as a constituent relationship.

## Validation and limitations

The generator:
- checks that required source files exist;
- parses the JSON-LD and composition data;
- checks composition references and restriction definitions;
- preserves every asserted class when generating entity type classes;
- checks the structural hierarchy, separate statistics classification, relation-based antiparticle classification, quark/antiquark disjointness, baryon/antibaryon/meson axioms, counterpart links and self-conjugate flags;
- writes Turtle and reparses the result;
- checks that the legacy constituent-occurrence vocabulary is absent.

The bundled example was generated successfully and reparsed as Turtle. The static checks also inspect the intended property characteristics and class restrictions. These checks are not a formal OWL 2 DL profile validation or a reasoner consistency test. Run an OWL 2 DL profile check and a reasoner such as HermiT in Protégé before treating the ontology as formally validated.

Also review scientific values and scope before academic use. The project is an educational model, not an independent scientific validation of all data.

## Git

The `.gitignore` excludes `.venv/`, `venv/`, Python caches, tests/lint caches, build directories and common editor/OS files. JSON/JSON-LD sources and generated Turtle are not ignored by default.
