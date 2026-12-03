"""Complete the symbolic post phases of the bundled connected recipes."""
import copy
from pathlib import Path

from .codec import pack, save
from .column_presentation import ensure_assigned_measure_filters
from .display_defaults import planning_display_defaults
from .forecast_review import apply_negative_variance, comparison_chart, from_sheet_assignment
from .identity import Registry
from .input_factories import formula_create, input_create
from .planning_presentation import apply_presentation
from .public_alignment import fresh_matrix_ids
from .validate import require_public_schema_acceptance, validate_plan


def _owner(name, raw, runtime_ids):
    pages = {sheet["displayName"]: sheet for sheet in raw["definition.json"]["sheets"]}
    page = pages[name]
    visual = next(
        item for item in page["workloadItemEntityVisuals"]
        if item["visualType"] == "PLANNING" and not item.get("isEmbedded")
    )
    visual_id = visual["visualId"]
    prefix = f"sheets/{page['recordGuid']}/visuals/{visual_id}/"
    return {
        "name": name,
        "sheet": page,
        "visualId": visual_id,
        "runtimeVisualId": runtime_ids[visual_id]["visualId"],
        "propertiesPath": prefix + "properties.json",
        "properties": raw[prefix + "properties.json"]["properties"],
        "recordsPath": prefix + "dataInput.json",
        "records": raw[prefix + "dataInput.json"]["columns"],
    }


def _record(owner, label):
    matches = [record for record in owner["records"] if record["name"] == label]
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous measure " + owner["name"] + " / " + label)
    return matches[0]


def _measures(owner):
    return {item["label"]: item["id"] for item in owner["properties"]["visualState"]["manage_measures"]}


def _add_record(owner, record, *, assignment=None, aggregation="Sum"):
    record.pop("columnType", None)
    record["visualId"] = owner["visualId"]
    record.setdefault("description", None)
    record["columnMeta"].setdefault("description", "")
    owner["records"].append(record)
    state = owner["properties"]["visualState"]
    order = len(state["manage_measures"])
    state["manage_measures"].append(
        {"id": record["measureGuid"], "label": record["name"], "order": order, "visible": True}
    )
    state["aggregation_config"]["measure_aggregation"][record["measureGuid"]] = {
        "row": aggregation,
        "column": aggregation,
    }
    if assignment is not None:
        owner["properties"]["pivotAssignments"].append(assignment)
    state["formatConfig"]["formatSize"] = max(state["formatConfig"].get("formatSize", 0), order + 1)


def _add_link(target, source, source_label, label):
    produced = copy.deepcopy(_record(source, source_label))
    produced["visualId"] = source["runtimeVisualId"]
    next_order = sum(1 for a in target["properties"]["pivotAssignments"] if a.get("bucketId") == "ameasure")
    assignment = from_sheet_assignment(
        produced, source["runtimeVisualId"], source["name"], label, "ameasure", next_order
    )
    record = {
        "columnMeta": {
            "data_type": "Number",
            "description": "",
            "id": assignment["measureGuid"],
            "label": label,
            "measure_type": {"Native": {"measure_role": "ACMeasure"}},
        },
        "dataInputType": 6,
        "description": None,
        "measureGuid": assignment["measureGuid"],
        "name": label,
        "visualId": target["visualId"],
    }
    _add_record(target, record, assignment=assignment)


def _add_formula(owner, registry, label, expression, symbols, aggregation="Formula"):
    ids = _measures(owner)
    resolved = {}
    for symbol, source_label in symbols.items():
        if source_label not in ids:
            raise ValueError("Formula dependency is unresolved: " + owner["name"] + " / " + source_label)
        resolved[symbol] = ids[source_label]
    measure_id = registry.custom(owner["sheet"]["recordGuid"] + ":post:" + label)
    record = formula_create(measure_id, label, expression, resolved)
    record["description"] = None
    record["dataInputType"] = 6
    _add_record(owner, record, aggregation=aggregation or "Formula")


def _add_commentary(owner, registry, label):
    measure_id = registry.custom(owner["sheet"]["recordGuid"] + ":post:" + label)
    record = input_create(
        measure_id,
        label,
        "LongText",
        {
            "default_value": None,
            "allow_entry_on_totals_or_subtotals": True,
            "prevent_null": None,
            "field_validation": "AnyValue",
            "minimum_length": None,
            "maximum_length": 4000,
        },
        "",
    )
    record["description"] = None
    record["dataInputType"] = 6
    _add_record(owner, record, aggregation="None")


def _assignment(owner, label):
    record = _record(owner, label)
    kind = next(iter(record["columnMeta"]["measure_type"]))
    if kind == "Native":
        assignments = [
            assignment for assignment in owner["properties"]["pivotAssignments"]
            if assignment.get("measureGuid") == record["measureGuid"]
        ]
        if len(assignments) == 1:
            return copy.deepcopy(assignments[0])
        if owner["name"] and assignments:
            return copy.deepcopy(assignments[0])
        raise ValueError("Missing Native assignment " + owner["name"] + " / " + label)
    produced = copy.deepcopy(record)
    produced["visualId"] = owner["runtimeVisualId"]
    return from_sheet_assignment(
        produced, owner["runtimeVisualId"], owner["name"], label, "AC", 0
    )


def compose(case, construction):
    if case["post"].get("quarterly"):
        raise ValueError("Complete usecase deployment does not yet implement quarterly Forecast composition")
    raw = copy.deepcopy(construction["raw"])
    runtime_ids = fresh_matrix_ids(raw["definition.json"]["sheets"])
    owners = {
        sheet["name"]: _owner(sheet["name"], raw, runtime_ids)
        for sheet in case["spec"]["sheets"]
    }
    registry = Registry(construction["registry"])
    for step in case["post"].get("steps", []):
        target = owners[step["sheet"]]
        for link in step.get("links", []):
            _add_link(
                target,
                owners[link["sourceSheet"]],
                link["sourceMeasure"],
                link["label"],
            )
        for formula in step.get("formulas", []):
            _add_formula(
                target,
                registry,
                formula["label"],
                formula["expression"],
                formula["symbols"],
                formula.get("aggregation", "Formula"),
            )
        if step.get("commentary"):
            _add_commentary(target, registry, step["commentary"])
        for label in step.get("negative", []):
            target["properties"] = apply_negative_variance(
                target["properties"], _measures(target)[label], label
            )

    for sheet in case["spec"]["sheets"]:
        owner = owners[sheet["name"]]
        ensure_assigned_measure_filters(owner["properties"])
        owner["properties"] = planning_display_defaults(owner["properties"], owner["records"])
        owner["properties"] = apply_presentation(
            owner["properties"],
            owner["records"],
            sheet["name"],
            sheet["header"],
            override_colors=True,
        )["properties"]

    pages = {sheet["displayName"]: sheet for sheet in raw["definition.json"]["sheets"]}
    for comparison in case["post"]["comparisons"]:
        owner = owners[comparison["owner"]]
        dashboard = pages[comparison["owner"] + " Dashboard"]
        charts = [
            item for item in dashboard["workloadItemEntityVisuals"]
            if item["visualType"] == "ANALYTICS_PLUS" and not item.get("isEmbedded")
        ]
        if len(charts) != 2:
            raise ValueError("Complete recipe requires two comparison charts for " + comparison["owner"])
        for chart in charts:
            path = f"sheets/{dashboard['recordGuid']}/visuals/{chart['visualId']}/properties.json"
            raw[path]["properties"] = comparison_chart(
                raw[path]["properties"],
                _assignment(owner, comparison["left"]),
                _assignment(owner, comparison["right"]),
                integrated=True,
            )

    for owner in owners.values():
        raw[owner["propertiesPath"]]["properties"] = owner["properties"]
        raw[owner["recordsPath"]]["columns"] = owner["records"]
    out = copy.deepcopy(construction)
    out["raw"] = raw
    out["registry"] = registry.entries
    out["envelope"] = pack(raw)
    out["composition"] = {
        "status": "locally-composed",
        "runtimeValidation": "not-run",
        "measures": {name: _measures(owner) for name, owner in owners.items()},
        "connections": [
            {
                "sourceSheet": link["sourceSheet"],
                "sourceMeasure": link["sourceMeasure"],
                "targetSheet": step["sheet"],
                "targetLabel": link["label"],
            }
            for step in case["post"].get("steps", [])
            for link in step.get("links", [])
        ],
    }
    validate_plan(raw)
    require_public_schema_acceptance(raw)
    from .application_defaults import baseline_requested, check_application_defaults
    if baseline_requested(out.get("buildRequest") or {}):
        check_application_defaults(raw, out.get("home"))
    return out


def complete(case, construction, run):
    result = compose(case, construction)
    save(run / "completed-construction.json", result)
    save(run / "completed-definition.json", result["envelope"])
    save(run / "composition.json", result["composition"])
    return result


def complete_recipe(key, model, run, name=None):
    """Construct the complete locally deployable recipe in one call."""
    from .usecases import prepare
    base, case, name = prepare(key, model, run, name)
    authored = complete(case, base, Path(run))
    save(
        Path(run) / "phase-ledger.json",
        {
            "base": "constructed",
            "modelFields": "resolved",
            "expected": case["expected"],
            "pending": ["create/import", "source-cache readiness", "native rendering and edit propagation"],
            "runtimeValidation": "not run",
            "completeness": "Complete connected recipe composed locally",
        },
    )
    return authored, case, name


def deliver(key, config, model, run, name=None):
    """Create and read back a complete recipe with one resumable command."""
    if name is None:
        name = config.get("name")
    if not name:
        raise ValueError("Delivery needs an explicit Plan display name")
    authored, case, _ = complete_recipe(key, model, run, name)
    if config.get("name") != name:
        raise ValueError("Destination and recipe names differ")
    from .workflow import publish_application
    delivery = publish_application(config, authored, run)
    evidence = {
        "planId": delivery["planId"],
        "construction": "passed",
        "import": delivery["import"],
        "savedDefinition": delivery["savedDefinition"],
        "dashboards": delivery["dashboards"],
        "home": delivery["home"],
        "expected": case["expected"],
        "sourceCacheReadiness": delivery["sourceCacheReadiness"],
        "phaseErrors": delivery["phaseErrors"],
        "originalScopeComplete": not delivery["phaseErrors"],
        "runtimeValidation": delivery["runtimeValidation"],
        "completion": ("Recipe saved; acceptance has unresolved phases" if delivery["phaseErrors"] else
                       "Recipe definition persisted and read back; runtime checks not run"),
    }
    save(Path(run) / "acceptance.json", evidence)
    return evidence
