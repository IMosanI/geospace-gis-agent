"""Explicit trusted built-in loader, with stable legacy catalog order."""
from .vector import definitions as vector_definitions, module_definition as vector_module
from .catalog import definitions as catalog_definitions, module_definition as catalog_module


def definitions():
    vector = vector_definitions()
    catalog = catalog_definitions()
    return [vector[0], catalog[0], *vector[1:]]


def module_definitions():
    """The composition entry point for developer-approved modules."""
    return [vector_module(), catalog_module()]
