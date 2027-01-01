# gemara-python

## What This Is

`gemara-python` provides generated Pydantic v2 models for
[Gemara](https://github.com/gemaraproj/gemara) v1 documents.
Use it to load, validate, and work with Gemara JSON or YAML in Python.

## How to Install

```bash
pip install gemara-python
```

## Getting Started

```python
from gemara.v1 import ControlCatalog, Lexicon, load

doc = load("catalog.yaml")  # dispatches on metadata.type

match doc:
    case ControlCatalog():
        print(len(doc.controls or []))
    case Lexicon():
        print(len(doc.terms))
```

`load` accepts a file path or open file. Use `loads` for JSON or YAML text and
bytes. Both return the model selected by `metadata.type`.

When the expected document type is already known, load it directly from the
model to receive that concrete type without dispatching:

```python
from gemara.v1 import GuidanceCatalog

guidance = GuidanceCatalog.from_file("guidance.yaml")
```

`from_file` accepts a file path or open file. `from_text` accepts JSON or YAML
text and bytes. Both validate the input as the selected document model.

## Reference

- `DOCUMENT_TYPES` contains the supported document models.
- `GemaraDocument` is the union type returned by `load` and `loads`.
- Catalog documents share the `Catalog` base and log documents share `Log`, so
  `isinstance(doc, Catalog)` or `isinstance(doc, Log)` narrows a dispatched
  document to its category.
- `SCHEMA_VERSION` is the Gemara release used to generate the models
- `__version__` is the installed `gemara-python` distribution version.
- Invalid input raises `GemaraError`, `UnknownDocumentTypeError`, or
  `pydantic.ValidationError`.
- `load` and `from_file` also propagate filesystem and stream I/O exceptions.

## Compatibility

These models are generated from one Gemara release, `SCHEMA_VERSION`. Properties
they do not recognize are accepted and dropped rather than carried onto the
model, so documents that only add optional fields still load.

A Gemara minor release can also change artifacts that are still experimental, or
add enum values. Documents that use those changes need a `gemara-python` release
generated from a matching schema.

## Known limitations

**These models are a structural validator, not a full Gemara validator.** CUE
enforces cross-field semantics — uniqueness via hidden `_unique*` fields,
referential integrity via comprehensions -- that cannot survive projection into
JSON Schema. Conditional requirements, such as a mapping needing `targets` unless
its relationship is `no-match`, are not checked either.

What still applies: required fields, enums, patterns, and length bounds. The
exception is the `assessment-logs` in an `EvaluationLog`, which load as plain
dictionaries and are not checked. To check one, validate it with `AssessmentLog`,
filling in `requirement.reference-id` from the control first if it is left out.

If you need full validation, run `cue vet` against the Gemara schemas.

## License

Apache-2.0.
