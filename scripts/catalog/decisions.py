"""Render Huron data-access approvals from a verified route and separate operator evidence."""

import argparse
import json
from pathlib import Path

from huron.applications.decisions.models import DecisionConfig
from huron.pkg.canonical import document_sha256


def decisions(report, evidence):
    """Require a complete one-to-one match. Never infer a storage location or entity ID."""
    if report["verified"] is not True or report["changes"]:
        raise ValueError("Run the Huron discovery verification first")
    route = report["route"]
    binding = dict(report["binding"])
    binding.pop("organization_id")
    tag = document_sha256(binding)
    if (
        route["binding"] != report["binding"]
        or not (tag == report["binding_fingerprint"] == route["binding_fingerprint"])
        or binding["revision"] < 1
        or binding["parent_revision"] < 1
    ):
        raise ValueError("Inconsistent Huron binding")
    address = {
        "realm": route["realm"],
        "catalog": route["catalog"],
        "namespace": [route["namespace"]],
    }
    # This approval format has only one namespace and binding fingerprint.
    # Never attach that evidence to a registration under a different path.
    names = route["repositories"] + route["operational_repositories"]
    if "repository_namespaces" in route and route["repository_namespaces"] != {
        name: address["namespace"] for name in names
    }:
        raise ValueError("Data-access approvals require one verified native namespace")
    for key, value in (address | {"deployment": route["deployment"]}).items():
        if binding["target"][key] != value or evidence[key] != value:
            raise ValueError(
                "Registration evidence belongs to a different native namespace"
            )
    if (
        evidence["instance_id"] != route["instance_id"]
        or evidence["binding_fingerprint"] != tag
    ):
        raise ValueError("Approval requires current deployment and binding evidence")
    prefix = route["prefix"]
    operations = [f"{prefix}_runs", f"{prefix}_state"]
    (reader,) = report["polaris_readers"]
    if len(reader["namespaces"]) != 1:
        raise ValueError("Data-access approvals require one verified native namespace")
    (child,) = reader["namespaces"]
    scientific = child["icechunk"]
    if (
        route["operational_repositories"] != operations
        or route["repositories"] != scientific
        or set(scientific).intersection(operations)
        or reader["catalog_id"] != binding["catalog_id"]
        or child["namespace_id"] != binding["namespace_id"]
        or child["namespace"] != address["namespace"]
        or child["identity"] != binding["target"]["identity"]
        or any(reader[k] != route[k] for k in ("deployment", "realm", "catalog"))
    ):
        raise ValueError("Reader and writer inventories disagree")
    if {evidence["audience"], *evidence["client_ids"]}.intersection(
        {"huron-web", "huron-cli", reader["client_id"]}
    ):
        raise ValueError("Use dedicated data-access clients and audience")
    rows = evidence["registrations"]
    if sorted(row["name"] for row in rows) != sorted(scientific + operations):
        raise ValueError("Provide one reviewed registration per repository")
    pins = []
    for row in rows:
        if set(row) != {"name", "registration_id", "location"}:
            raise ValueError("Supply exactly name, registration_id and location")
        pins.append(
            {
                **address,
                **row,
                "format": "icechunk",
                "table_uuid": None,
                "binding_fingerprint": tag,
            }
        )
    return DecisionConfig.model_validate(
        {
            **{
                key: evidence[key]
                for key in ("instance_id", "deployment", "audience", "client_ids")
            },
            "registrations": pins,
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    try:
        config = decisions(
            json.loads(args.report.read_text()), json.loads(args.evidence.read_text())
        )
    except (LookupError, TypeError, ValueError) as error:
        raise SystemExit(
            f"Check the verified report and private registration evidence ({type(error).__name__})."
        ) from None
    print(config.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
