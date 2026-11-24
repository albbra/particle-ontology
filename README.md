# Particle and Chemical Element Ontology — Project v2

A modular, JSON/JSON-LD-driven project that generates a Turtle ontology using OWL constructs intended for the OWL 2 DL profile.

## Project contents

- `project.json` — ontology IRI, version, metadata and generator settings.
- `ontology.jsonld` — ontology vocabulary: classes, class hierarchy, object/data properties, domains, ranges and logical schema axioms.
- `particles.jsonld` — particle individuals and their properties.
- `elements.jsonld` — chemical element individuals and properties.
- `isotopes.jsonld` — isotope individuals and properties.
- `nuclei.jsonld` — atomic nucleus individuals and properties.
- `atoms.jsonld` — atom individuals and properties.
- `composition.json` — composition quantities and class-level restrictions.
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

### Particle, element, isotope, nucleus and atom records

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

The generator creates corresponding `ProtonType` and `NeutronType` classes and expresses their compositions with OWL 2 DL qualified-cardinality restrictions. It also generates an `allValuesFrom` union restriction to limit the allowed constituent classes.

No named `ConstituentOccurrence` individuals are generated. The required constituents are represented as anonymous logical fillers inferred under OWL's open-world semantics.

## Git

The `.gitignore` excludes `.venv/`, `venv/`, Python caches, test/lint caches, build directories and common editor/OS files. JSON/JSON-LD sources and the generated Turtle file are not ignored by default.

## Validation and limitations

The generator:
- checks that required source files exist;
- parses the JSON-LD and composition data;
- checks composition references and restriction definitions;
- writes Turtle and reparses the result;
- checks that the legacy constituent-occurrence vocabulary is absent.

The bundled example was generated successfully and reparsed as Turtle. This is a syntax/structure check, **not** a formal OWL 2 DL profile validation or a reasoner consistency test. Run an OWL 2 DL profile check and a reasoner such as HermiT in Protégé before treating the ontology as formally validated.

Also review scientific values and scope before academic use. The project is not an independent scientific validation of the data.

## Modelling note

Qualified cardinality restrictions state how many distinct fillers of a given class must exist. They do not create named, individually browsable constituent objects. If each constituent later needs its own identity or individual-specific properties, an explicit occurrence model may be needed for that use case.
