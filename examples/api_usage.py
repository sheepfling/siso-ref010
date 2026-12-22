"""Run from the repository root after installing: python -m examples.api_usage"""

from siso_ref010 import EntityType, SisoRef010API, decode_key, encode_entity
from siso_ref010.api import EntityLookupError


def main() -> None:
    api = SisoRef010API()
    fields = (1, 3, 153, 6, 4, 2, 0)
    details = api.describe(fields)
    print(details.display_description)
    resolution = api.resolve_entity(fields)
    print(resolution.human_outcome)
    assert api.describe(resolution.entity) == details

    for hit in api.search("F803", limit=10).hits:
        print(f"{hit.entity}: {hit.description}")
    categories = api.categories(kind=1, domain=4, country=153)
    print(tuple(choice.description for choice in categories.items))
    for table in api.enumeration_tables("PDU Type"):
        print(table.uid, table.name)

    encoding = encode_entity(details.entity)
    assert api.describe_key(encoding.key) == details
    assert api.describe_bytes(encoding.wire_bytes) == details
    assert decode_key(encoding.key).entity == details.entity

    inputs = [details.entity, EntityType(1, 2, 225, 1, 3, 3, 4)]
    for result in api.describe_many(inputs, errors="collect"):
        if isinstance(result, EntityLookupError):
            print(result.index, result.code, result.message)
        else:
            print(result.description)


if __name__ == "__main__":
    main()
