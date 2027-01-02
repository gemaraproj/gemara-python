"""Unit tests for the hermetic parts of codegen (no datamodel-codegen run)."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import generate
import pytest


def _schema() -> dict[str, Any]:
    return {
        "$defs": {
            "ArtifactType": {"enum": ["ControlCatalog", "Lexicon"]},
            "ControlCatalog": {
                "type": "object",
                "properties": {
                    "metadata": {
                        "type": "object",
                        "properties": {"type": {"const": "ControlCatalog"}},
                    }
                },
            },
            "Lexicon": {
                "type": "object",
                "properties": {
                    "metadata": {
                        "type": "object",
                        "properties": {"type": {"const": "Lexicon"}},
                    }
                },
            },
            "Catalog": {
                "type": "object",
                "properties": {"metadata": {"$ref": "#/$defs/Metadata"}},
            },
        }
    }


def test_inject_metadata_titles_extracts_each_narrowed_metadata() -> None:
    schema = _schema()
    generate.inject_metadata_titles(schema)
    props = schema["$defs"]["ControlCatalog"]["properties"]
    assert props["metadata"] == {"$ref": "#/$defs/ControlCatalogMetadata"}
    assert schema["$defs"]["ControlCatalogMetadata"] == {
        "allOf": [
            {"$ref": "#/$defs/Metadata"},
            {"properties": {"type": {"const": "ControlCatalog"}}, "type": "object"},
        ]
    }


def test_inject_metadata_titles_returns_the_discriminator_map() -> None:
    doc_types = generate.inject_metadata_titles(_schema())
    assert doc_types == {"ControlCatalog": "ControlCatalog", "Lexicon": "Lexicon"}


def test_inject_metadata_titles_leaves_unnarrowed_metadata_alone() -> None:
    """The base Catalog's metadata is a plain $ref and must not be retitled."""
    schema = _schema()
    generate.inject_metadata_titles(schema)
    assert schema["$defs"]["Catalog"]["properties"]["metadata"] == {"$ref": "#/$defs/Metadata"}


def test_check_document_types_accepts_agreement_with_artifact_type() -> None:
    schema = _schema()
    doc_types = generate.inject_metadata_titles(schema)
    generate.check_document_types(schema, doc_types)  # does not raise


def test_check_document_types_rejects_a_missing_discriminator() -> None:
    """A destroyed discriminator must fail loudly at generation time."""
    schema = _schema()
    del schema["$defs"]["Lexicon"]["properties"]["metadata"]["properties"]
    doc_types = generate.inject_metadata_titles(schema)
    with pytest.raises(generate.GenerateError, match="Lexicon"):
        generate.check_document_types(schema, doc_types)


def test_recover_assessment_log_element_type() -> None:
    schema = json.loads(generate.SCHEMA_PATH.read_text(encoding="utf-8"))

    generate.fold_hidden_definitions(schema)
    generate.recover_assessment_log_element_type(schema)

    logs = schema["$defs"]["ControlEvaluation"]["properties"]["assessment-logs"]

    assert "allOf" not in logs
    assert logs["items"] == {"$ref": "#/$defs/AssessmentLog"}
    assert logs["minItems"] == 1


def test_ignore_unknown_properties_reopens_closed_objects() -> None:
    """Gemara v1 evolves additively, so a v1.5.0 reader must tolerate v1.6.0 fields.

    The key is removed rather than set to `true`: an unset `additionalProperties`
    generates no `extra` setting, and pydantic's default is "ignore" -- unknown
    properties are accepted and not carried onto the model, matching go-gemara,
    where a field absent from the struct is neither stored nor re-marshalled.
    """
    schema = {"$defs": {"Doc": {"type": "object", "additionalProperties": False, "properties": {}}}}
    generate.ignore_unknown_properties(schema)
    assert "additionalProperties" not in schema["$defs"]["Doc"]


def test_ignore_unknown_properties_reaches_nested_objects() -> None:
    schema: dict[str, Any] = {
        "$defs": {
            "Doc": {
                "type": "object",
                "additionalProperties": False,
                "properties": {"inner": {"type": "object", "additionalProperties": False}},
            }
        }
    }
    generate.ignore_unknown_properties(schema)
    assert "additionalProperties" not in schema["$defs"]["Doc"]["properties"]["inner"]


def test_ignore_unknown_properties_leaves_schemas_alone_that_never_closed() -> None:
    """Only `false` is flipped; a schema constraining additionalProperties by type is untouched."""
    schema = {"$defs": {"Doc": {"type": "object", "additionalProperties": {"type": "string"}}}}
    generate.ignore_unknown_properties(schema)
    assert schema["$defs"]["Doc"]["additionalProperties"] == {"type": "string"}


def test_fold_hidden_definitions_replaces_refs_with_base_definitions() -> None:
    schema: dict[str, Any] = {
        "$defs": {
            "Mapping": {"type": "object"},
            "AssessmentLog": {"type": "object"},
            "FutureBase": {"type": "object"},
            "_MappingStrict": {"$ref": "#/$defs/Mapping", "type": "object"},
            "_AssessmentLogStrict": {"$ref": "#/$defs/AssessmentLog", "type": "object"},
            "_FutureWrapper": {"$ref": "#/$defs/FutureBase", "type": "object"},
            "Document": {
                "properties": {
                    "mapping": {"$ref": "#/$defs/_MappingStrict"},
                    "logs": {"items": {"$ref": "#/$defs/_AssessmentLogStrict"}, "type": "array"},
                    "future": {"$ref": "#/$defs/_FutureWrapper"},
                }
            },
        }
    }

    merged = generate.fold_hidden_definitions(schema)

    assert merged == 3
    assert schema["$defs"]["Document"]["properties"]["mapping"] == {"$ref": "#/$defs/Mapping"}
    assert schema["$defs"]["Document"]["properties"]["logs"]["items"] == {"$ref": "#/$defs/AssessmentLog"}
    assert schema["$defs"]["Document"]["properties"]["future"] == {"$ref": "#/$defs/FutureBase"}
    assert "_MappingStrict" not in schema["$defs"]
    assert "_AssessmentLogStrict" not in schema["$defs"]
    assert "_FutureWrapper" not in schema["$defs"]


def test_fold_hidden_definitions_rejects_hidden_constraints() -> None:
    schema: dict[str, Any] = {
        "$defs": {
            "Base": {"type": "object"},
            "_Constrained": {"$ref": "#/$defs/Base", "required": ["value"], "type": "object"},
        }
    }

    with pytest.raises(generate.GenerateError, match="cannot be safely folded"):
        generate.fold_hidden_definitions(schema)


def test_render_registry_emits_sorted_typed_entries() -> None:
    source = generate.render_registry(
        {"Lexicon": "Lexicon", "ControlCatalog": "ControlCatalog"},
        schema_version="1.5.0",
        model_names=["ControlCatalog", "Lexicon"],
    )
    assert 'SCHEMA_VERSION: Final[str] = "1.5.0"' in source
    assert '"ControlCatalog": _models.ControlCatalog,' in source
    assert source.index('"ControlCatalog"') < source.index('"Lexicon"')
    assert "Do not edit" in source
    assert "GemaraDocument: TypeAlias = _models.ControlCatalog | _models.Lexicon" in source
    assert '"GemaraDocument"' in source


def test_public_model_names_reads_classes_from_source() -> None:
    names = generate.public_model_names("class Alpha(BaseModel):\n    pass\n\n\nclass _Private:\n    pass\n")
    assert names == ["Alpha"]


def test_render_models_excludes_denylisted_names_from_all() -> None:
    source = generate.render_models(
        "from __future__ import annotations\n\n"
        "class Catalog(BaseModel):\n    pass\n\n\n"
        "class Log(BaseModel):\n    pass\n\n\n"
        "class Alpha(BaseModel):\n    pass\n",
        ["Alpha", "Model", "Type"],
        ["Alpha"],
    )
    assert '"Alpha",' in source
    assert '"Model",' not in source
    assert '"Type",' not in source
    assert "from gemara.v1._document import GemaraDocumentModel" in source
    assert "class Alpha(GemaraDocumentModel):" in source


def test_render_models_makes_category_bases_document_models() -> None:
    source = generate.render_models(
        "from __future__ import annotations\n\nclass Catalog(BaseModel):\n    pass\n\n\n"
        "class Log(BaseModel):\n    pass\n\n\n"
        "class ControlCatalog(BaseModel):\n    pass\n",
        ["Catalog", "Log", "ControlCatalog"],
        ["ControlCatalog"],
    )
    assert "class Catalog(GemaraDocumentModel):" in source
    assert "class ControlCatalog(Catalog):" in source


def test_recover_array_allof_element_type_collapses_a_single_items_arm() -> None:
    """EnforcementLog.actions shape: one arm is comprehension metadata with no
    `items`, the other carries the real element type. Exactly one arm has
    `items`, so the node collapses to that arm, keeping the outer `description`
    since the winning arm does not define one of its own.
    """
    node: dict[str, Any] = {
        "allOf": [
            {"description": "Enforce that Clear dispositions only contain Passed results", "type": "array"},
            {"items": {"$ref": "#/$defs/ActionResult"}, "minItems": 1, "type": "array"},
        ],
        "description": "actions is the list of enforcement actions performed",
    }
    schema: dict[str, Any] = {"$defs": {"EnforcementLog": {"properties": {"actions": node}}}}
    collapsed = generate.recover_array_allof_element_type(schema)
    actions = schema["$defs"]["EnforcementLog"]["properties"]["actions"]
    assert "allOf" not in actions
    assert actions["items"] == {"$ref": "#/$defs/ActionResult"}
    assert actions["minItems"] == 1
    assert actions["description"] == "actions is the list of enforcement actions performed"
    assert collapsed == 1


def test_recover_array_allof_element_type_leaves_multi_item_arms_untouched() -> None:
    """ControlEvaluation.assessment-logs shape: all three arms carry `items`, so
    which is authoritative is ambiguous and the node must be left alone.
    """
    node: dict[str, Any] = {
        "allOf": [
            {"items": {"type": "object"}, "type": "array"},
            {"items": {"$ref": "#/$defs/_AssessmentLogStrict"}, "minItems": 1, "type": "array"},
            {"items": {"$ref": "#/$defs/AssessmentLog"}, "minItems": 1, "type": "array"},
        ],
        "description": "assessment logs",
    }
    schema: dict[str, Any] = {"$defs": {"ControlEvaluation": {"properties": {"assessment-logs": node}}}}
    before = json.loads(json.dumps(schema))
    collapsed = generate.recover_array_allof_element_type(schema)
    assert schema == before
    assert collapsed == 0


def test_recover_array_allof_element_type_leaves_non_array_allof_untouched() -> None:
    """MappingTarget.strength shape: arms are `number`/`integer`, not `array`."""
    node: dict[str, Any] = {
        "allOf": [{"type": "number"}, {"maximum": 10, "minimum": 1, "type": "integer"}],
        "description": "strength",
    }
    schema: dict[str, Any] = {"$defs": {"MappingTarget": {"properties": {"strength": node}}}}
    before = json.loads(json.dumps(schema))
    collapsed = generate.recover_array_allof_element_type(schema)
    assert schema == before
    assert collapsed == 0


def test_ruff_format_reports_missing_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing Ruff executable should produce a clear generator error."""

    def missing_ruff(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("ruff executable not found")

    monkeypatch.setattr(subprocess, "run", missing_ruff)

    with pytest.raises(generate.GenerateError, match="could not run ruff format"):
        generate.ruff_format(generate.MODELS_PATH)


def test_drop_conditional_requirements_removes_presence_conditions() -> None:
    """Gemara 1.7.0's Mapping shape: "targets is required unless relationship is
    no-match". Left in place, codegen emits Mapping1..3 instead of Mapping.
    """
    schema: dict[str, Any] = {
        "$defs": {
            "Mapping": {
                "type": "object",
                "allOf": [
                    {"anyOf": [{"properties": {"relationship": {"enum": ["no-match"]}}}, {"required": ["targets"]}]}
                ],
                "properties": {"relationship": {"type": "string"}, "targets": {"type": "array"}},
                "required": ["relationship"],
            }
        }
    }
    dropped = generate.drop_conditional_requirements(schema)
    assert schema["$defs"]["Mapping"] == {
        "type": "object",
        "properties": {"relationship": {"type": "string"}, "targets": {"type": "array"}},
        "required": ["relationship"],
    }
    assert dropped == 1


def test_drop_conditional_requirements_keeps_other_allof_arms() -> None:
    schema: dict[str, Any] = {
        "$defs": {
            "Doc": {
                "type": "object",
                "allOf": [{"$ref": "#/$defs/Base"}, {"anyOf": [{"required": ["a"]}, {"required": ["b"]}]}],
                "properties": {"a": {}, "b": {}},
            }
        }
    }
    generate.drop_conditional_requirements(schema)
    assert schema["$defs"]["Doc"]["allOf"] == [{"$ref": "#/$defs/Base"}]


def test_drop_conditional_requirements_keeps_alternatives_that_add_properties() -> None:
    """An alternative naming a property the object lacks is a real union, not a condition."""
    schema: dict[str, Any] = {
        "$defs": {
            "Doc": {
                "type": "object",
                "allOf": [{"anyOf": [{"properties": {"extra": {"type": "string"}}}, {"required": ["a"]}]}],
                "properties": {"a": {}},
            }
        }
    }
    before = json.loads(json.dumps(schema))
    assert generate.drop_conditional_requirements(schema) == 0
    assert schema == before


def test_drop_negated_string_alternatives_keeps_the_shared_pattern() -> None:
    """Gemara 1.7.0's Digest shape. Pydantic cannot express `not`, so codegen
    would emit Digest1 | Digest2, where the second accepts what the first rejects.
    """
    schema: dict[str, Any] = {
        "$defs": {
            "Digest": {
                "type": "string",
                "pattern": "^[a-z0-9]+:.+$",
                "anyOf": [
                    {"type": "string", "pattern": "^sha256:[a-f0-9]{64}$"},
                    {"type": "string", "not": {"pattern": "^sha256:"}},
                ],
            }
        }
    }
    assert generate.drop_negated_string_alternatives(schema) == 1
    assert schema["$defs"]["Digest"] == {"type": "string", "pattern": "^[a-z0-9]+:.+$"}


def test_drop_negated_string_alternatives_leaves_plain_unions() -> None:
    schema: dict[str, Any] = {
        "$defs": {"EvidenceType": {"anyOf": [{"$ref": "#/$defs/ArtifactType"}, {"type": "string"}]}}
    }
    before = json.loads(json.dumps(schema))
    assert generate.drop_negated_string_alternatives(schema) == 0
    assert schema == before


def test_recover_array_allof_element_type_merges_arms_with_identical_items() -> None:
    """Gemara 1.7.0's evidence shape: two arms name the same element type, and
    the constraint-only arms do not repeat `type: array`.
    """
    item = {"$ref": "#/$defs/Evidence"}
    node: dict[str, Any] = {
        "allOf": [
            {"type": "array"},
            {"minItems": 1},
            {"items": item, "prefixItems": [item]},
            {"items": item, "minItems": 1, "prefixItems": [item], "type": "array"},
        ],
        "description": "evidence",
    }
    schema: dict[str, Any] = {"$defs": {"AssessmentLog": {"properties": {"evidence": node}}}}
    assert generate.recover_array_allof_element_type(schema) == 1
    assert schema["$defs"]["AssessmentLog"]["properties"]["evidence"] == {
        "items": item,
        "minItems": 1,
        "prefixItems": [item],
        "type": "array",
        "description": "evidence",
    }


def test_check_model_names_rejects_numbered_duplicates() -> None:
    """codegen resolves a name collision by numbering, which silently renames public classes."""
    with pytest.raises(generate.GenerateError, match="Mapping1"):
        generate.check_model_names(["MappingTarget", "Mapping1"], {"Mapping": {}, "MappingTarget": {}})


def test_check_model_names_rejects_a_renamed_definition() -> None:
    with pytest.raises(generate.GenerateError, match="EvidenceModel"):
        generate.check_model_names(["EvidenceModel"], {"Evidence": {}})


def test_check_model_names_accepts_schema_names() -> None:
    generate.check_model_names(["Evidence", "Mapping"], {"Evidence": {}, "Mapping": {}})


def test_recover_array_allof_element_type_leaves_identical_inline_items() -> None:
    """Gemara 1.7.0's ControlEvaluation.assessment-logs: the arms agree, but as an
    inlined AssessmentLog. Naming that type is left to
    `recover_assessment_log_element_type`.
    """
    item = {"type": "object", "properties": {"requirement": {"$ref": "#/$defs/EntryMapping"}}}
    node: dict[str, Any] = {"allOf": [{"items": item}, {"items": item, "minItems": 1, "type": "array"}]}
    schema: dict[str, Any] = {"$defs": {"ControlEvaluation": {"properties": {"assessment-logs": node}}}}
    before = json.loads(json.dumps(schema))
    assert generate.recover_array_allof_element_type(schema) == 0
    assert schema == before


def test_extract_narrowed_definitions_names_the_subclass_after_its_owner() -> None:
    """Gemara 1.7.0's Policy.stakeholders: #Stakeholders with `assignments` required."""
    props = {"assignments": {"type": "array"}, "roles": {"type": "array", "description": "general"}}
    narrowed_props = {"assignments": {"type": "array"}, "roles": {"type": "array", "description": "policy"}}
    schema: dict[str, Any] = {
        "$defs": {
            "Stakeholders": {"type": "object", "properties": props, "required": ["roles"]},
            "Policy": {
                "type": "object",
                "properties": {
                    "stakeholders": {
                        "type": "object",
                        "description": "who is involved",
                        "properties": narrowed_props,
                        "required": ["assignments", "roles"],
                    }
                },
            },
        }
    }
    assert generate.extract_narrowed_definitions(schema) == 1
    assert schema["$defs"]["Policy"]["properties"]["stakeholders"] == {
        "$ref": "#/$defs/PolicyStakeholders",
        "description": "who is involved",
    }
    assert schema["$defs"]["PolicyStakeholders"] == {
        "allOf": [
            {"$ref": "#/$defs/Stakeholders"},
            {
                "type": "object",
                "properties": {"assignments": {"type": "array"}},
                "required": ["assignments", "roles"],
            },
        ]
    }


def test_extract_narrowed_definitions_ignores_unrelated_inline_objects() -> None:
    schema: dict[str, Any] = {
        "$defs": {
            "Stakeholders": {"type": "object", "properties": {"roles": {"type": "array"}}},
            "Policy": {
                "type": "object",
                "properties": {"stakeholders": {"type": "object", "properties": {"other": {"type": "string"}}}},
            },
        }
    }
    before = json.loads(json.dumps(schema))
    assert generate.extract_narrowed_definitions(schema) == 0
    assert schema == before


def test_drop_conditional_requirements_keeps_alternatives_that_type_a_property() -> None:
    """Alternatives that give a declared property its type are a real union, not a condition."""
    schema: dict[str, Any] = {
        "$defs": {
            "Doc": {
                "type": "object",
                "allOf": [
                    {
                        "anyOf": [
                            {"properties": {"kind": {"const": "a"}, "config": {"$ref": "#/$defs/Actor"}}},
                            {"properties": {"kind": {"const": "b"}, "config": {"$ref": "#/$defs/Role"}}},
                        ]
                    }
                ],
                "properties": {"kind": {"type": "string"}, "config": {}},
            }
        }
    }
    before = json.loads(json.dumps(schema))
    assert generate.drop_conditional_requirements(schema) == 0
    assert schema == before


def _group_and_role(inline: dict[str, Any]) -> dict[str, Any]:
    """Gemara 1.7.0's Group and Role: the same properties, but Group requires more of them."""
    properties = {"id": {"type": "string"}, "title": {"type": "string"}, "description": {"type": "string"}}
    return {
        "$defs": {
            "Role": {"type": "object", "properties": properties, "required": ["id", "title"]},
            "Group": {"type": "object", "properties": properties, "required": ["description", "id", "title"]},
            "Policy": {
                "type": "object",
                "properties": {"owner": {"type": "object", "properties": properties} | inline},
            },
        }
    }


def test_extract_narrowed_definitions_references_an_exact_copy() -> None:
    schema = _group_and_role({"description": "who owns it", "required": ["description", "id", "title"]})
    assert generate.extract_narrowed_definitions(schema) == 1
    assert schema["$defs"]["Policy"]["properties"]["owner"] == {
        "$ref": "#/$defs/Group",
        "description": "who owns it",
    }
    assert schema["$defs"].keys() == {"Role", "Group", "Policy"}


def test_extract_narrowed_definitions_rejects_an_ambiguous_base() -> None:
    schema = _group_and_role({"required": ["description", "id", "title"]})
    schema["$defs"]["Group"]["required"] = ["id"]
    with pytest.raises(generate.GenerateError, match=r"'owner' in 'Policy'.*Group, Role"):
        generate.extract_narrowed_definitions(schema)


def test_extract_narrowed_definitions_leaves_copies_with_other_constraints() -> None:
    """Replacing the copy would discard the extra constraint without a trace."""
    schema = _group_and_role({"required": ["description", "id", "title"], "allOf": [{"$ref": "#/$defs/Role"}]})
    before = json.loads(json.dumps(schema))
    assert generate.extract_narrowed_definitions(schema) == 0
    assert schema == before


def test_check_model_names_rejects_any_name_the_schema_does_not_define() -> None:
    """An inline object is named after its field, so nothing collides and no number is added."""
    with pytest.raises(generate.GenerateError, match="Raci"):
        generate.check_model_names(["Raci"], {})


def test_check_model_names_rejects_a_definition_without_a_class() -> None:
    definitions = {"Evidence": {"type": "object", "properties": {"id": {"type": "string"}}}}
    with pytest.raises(generate.GenerateError, match="no class for Evidence"):
        generate.check_model_names([], definitions)


def test_check_model_names_accepts_known_inline_models() -> None:
    generate.check_model_names(sorted(generate.INLINE_MODEL_NAMES), {})


def test_fold_hidden_definitions_folds_evidence_strict() -> None:
    """_EvidenceStrict carries an inaccurate required constraint and folds into Evidence."""
    schema: dict[str, Any] = {
        "$defs": {
            "Evidence": {"type": "object", "properties": {"source": {"type": "string"}}},
            "_EvidenceStrict": {
                "$ref": "#/$defs/Evidence",
                "required": ["source"],
                "type": "object",
            },
            "AuditEntry": {
                "type": "object",
                "properties": {"evidence": {"$ref": "#/$defs/_EvidenceStrict"}},
            },
        }
    }
    assert generate.fold_hidden_definitions(schema) == 1
    assert "_EvidenceStrict" not in schema["$defs"]
    assert schema["$defs"]["AuditEntry"]["properties"]["evidence"] == {"$ref": "#/$defs/Evidence"}


def test_fold_hidden_definitions_rejects_other_constrained_hidden_defs() -> None:
    """Only _EvidenceStrict is exempted; any other constrained hidden def must still fail."""
    schema: dict[str, Any] = {
        "$defs": {
            "Evidence": {"type": "object"},
            "_OtherStrict": {"$ref": "#/$defs/Evidence", "required": ["source"]},
        }
    }
    with pytest.raises(generate.GenerateError, match="_OtherStrict"):
        generate.fold_hidden_definitions(schema)
