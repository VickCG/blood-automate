# Workflow files

A workflow is one YAML document of at most 64 KiB. The compiler reads all of it before anything runs and refuses whatever it does not recognise. Anchors, aliases, tags, several documents, duplicate keys and non-string keys are refused.

[A validated example](../examples/route_quality/workflow.yaml):

```sh
blood-automate validate examples/route_quality/workflow.yaml
```

## Fields

| Field | Rule |
| --- | --- |
| `version` | The integer `1` |
| `id` | A name: letters, digits, `_`, `-`, `.`, `:`, at most 64 bytes, starting with a letter or digit |
| `trigger.type` | `manual` or `interval`, described in [scheduling](scheduling.md) |
| `steps` | 1 to 128 steps and at most 512 dependency edges |

Each step:

| Field | Rule |
| --- | --- |
| `id` | A name, unique in the workflow. `run` is reserved |
| `action` | A [registered action](actions.md) |
| `needs` | Step ids that must finish first |
| `when` | `{step, field, equals}`. `step` must be listed in `needs` and `field` must be an output of its action |
| `input` | For each input of the action, `{from: run, field: NAME}` or `{from: STEP, field: NAME}` where `STEP` is listed in `needs` |
| `max_attempts` | 1 to 10, default 3, counting the first attempt |
| `timeout_seconds` | 1 to 86400, default 300, for one attempt |
| `deadline_seconds` | 1 to 604800, default 3600, for all attempts of the step |

Values are null, booleans, signed 64-bit integers and strings of at most 4096 bytes. They stay distinct: `0`, `false`, `""`, `null` and a missing field are five different things. Floating point is refused. `equals` cannot be null and never converts between types.

Steps run in dependency order. Steps that are ready at the same time run in the order the file declares them.

## Built-in actions

| Action | Input | Output | Behavior |
| --- | --- | --- | --- |
| `local.record` | `result`: any value | `result`: the same value | No external effect |

## Validation result

`validate` writes nothing and starts nothing. It prints one line of JSON.

```json
{"contract":1,"valid":true,"workflow":"route_quality","digest":"<sha256 of the file>","order":["observe","eligible","held"]}
```

A refused file exits 2 and prints `{"contract":1,"code":"E_…","subject":"…"}`. The same code and subject go to standard error.

| Code | Meaning |
| --- | --- |
| `E_FILE` | The file cannot be opened or is not a regular file |
| `E_PLAN_SIZE` | The file or one text value is too large |
| `E_PLAN_ENCODING` | Not UTF-8 |
| `E_PLAN_SYNTAX` | Not one YAML document, or a key is repeated |
| `E_PLAN_FEATURE` | An anchor, alias or tag |
| `E_PLAN_KEY` | A key that is not a plain name |
| `E_PLAN_TYPE` | A value of the wrong type |
| `E_PLAN_MISSING`, `E_PLAN_UNKNOWN_FIELD` | A required field is absent, or an unknown one is present |
| `E_PLAN_VERSION`, `E_PLAN_TRIGGER`, `E_PLAN_NAME` | Unsupported version or trigger, or an invalid name |
| `E_PLAN_TIMEZONE` | A timezone other than `UTC` |
| `E_PLAN_LIMIT` | A count or budget outside its range |
| `E_PLAN_DUPLICATE` | A repeated step id or dependency |
| `E_PLAN_ACTION` | An action that is not registered |
| `E_PLAN_DEPENDENCY`, `E_PLAN_CYCLE` | A dependency that does not exist, or a cycle |
| `E_PLAN_REFERENCE` | A reference to a step that is not listed in `needs` |
| `E_PLAN_FIELD`, `E_PLAN_INPUT`, `E_PLAN_VALUE` | An unknown output field, inputs that do not match the action, or a value the field cannot take |

`E_USAGE` on standard error, with exit 2 and nothing on standard output, means the command line itself was not understood.
