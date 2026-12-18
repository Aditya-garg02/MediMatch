from fastapi.routing import APIRoute
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

from medimatch import admin, assessments, auth, directory, intake, privacy, reports
from medimatch.main import app


def test_openapi_shape_and_registered_routes():
    contract = app.openapi()
    validate(contract)
    modules = (admin, assessments, auth, directory, intake, privacy, reports)
    routes = {(method.lower(), route.path) for module in modules for route in module.router.routes
              if isinstance(route, APIRoute) for method in route.methods}
    routes.add(("get", "/health"))
    expected = {(method, path) for path, operations in contract["paths"].items()
                for method in operations if method != "parameters"}
    assert routes == expected


def test_openapi_examples_and_security():
    contract = app.openapi()
    examples = 0
    for operations in contract["paths"].values():
        for method, operation in operations.items():
            if method == "parameters":
                continue
            bodies = [operation.get("requestBody", {}), *operation["responses"].values()]
            for body in bodies:
                for content in body.get("content", {}).values():
                    for example in content.get("examples", {}).values():
                        Draft202012Validator(
                            {"components": contract["components"], **content["schema"]}, format_checker=FormatChecker(),
                        ).validate(example["value"])
                        examples += 1
    assert examples >= 4
    assert contract["paths"]["/reports"]["post"]["security"] == [{"AccessCookie": [], "Csrf": []}]
    public = contract["paths"]["/directory/specialist-centers"]["get"]
    assert public["security"] == []
    assert {item["name"] for item in public["parameters"]} == {
        "need", "specialtyCode", "listingType", "state", "city", "pinCode", "ownership",
        "nabhOnly", "pmjayOnly", "emergencyOnly",
    }
