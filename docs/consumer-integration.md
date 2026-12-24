# Simulation lookup cookbook

Use the installed package to read an eight-byte field, check a match and
handle a stream. The Python snippets run in order with the same `api`.
You can skip the checkout commands if you installed a wheel.

## Run the example

From the repository root, run the [short tour](../examples/api_usage.py)
or inspect individual codes with the [sample application](../examples/entity_type_consumer.py).

```sh
python -m examples.api_usage
python -m examples.entity_type_consumer
python -m examples.entity_type_consumer --standard-version 35
python -m examples.entity_type_consumer --entity-type 1.2.225.1.3.255.0
```

The last command shows which fields resolved and where the unknown value occurs.

## Read the Entity Type field

Choose the edition agreed on by the simulation participants. Reuse one API
instance for that edition. The eight bytes below represent just the network-order
Entity Type field. The caller extracts that field from the PDU.

```python
from siso_ref010 import SisoRef010API

api = SisoRef010API.bundled(37)
wire = bytes.fromhex("0103009906040200")
item = api.describe_bytes(wire)
assert item.entity.to_bytes() == wire
assert item.description == "F803 Tromp"
assert item.unspecified_components == ("extra",)
print(item.display_description)
```

Keep the original `item.entity` for forwarding, logging or comparison. A label
can describe only the matched part of a code. For a packed key, use
`api.describe_key(key)`. For decoded fields, pass a tuple to `api.describe()`.

## Require a complete match

In v37, changing the last byte to 255 leaves the same short label but makes
extra unknown. Use the status when displaying partial results. For a workflow
that requires every field to resolve, call `describe_exact()`.

```python
from siso_ref010 import SisoRef010Error

unknown = api.describe((1, 3, 153, 6, 4, 2, 255))
assert not unknown.is_exact and unknown.matched_depth == 6
assert unknown.unresolved_components == ("extra",)

try:
    api.describe_exact(unknown.entity)
except SisoRef010Error as error:
    assert error.code == "entity_not_exact"
    print(error.context["unresolved_components"])
```

For source evidence use `api.explain_entity(unknown.entity)`. Check
`resolution.match_modes` on the explanation if the application has specific
rules for generic countries, ranges or referenced rows.

## Process a stream

Pass an iterator of numeric codes from your decoder. This example keeps the
input order, reports the rejected row and continues through the next good row.

```python
from siso_ref010 import EntityLookupError

complete = (1, 2, 225, 1, 3, 3, 4)
feed = iter([complete, unknown.entity.as_tuple(), complete])
for result in api.iter_descriptions(feed, exact=True, errors="collect"):
    if isinstance(result, EntityLookupError):
        print(result.index, result.code, result.context)
    else:
        print(result.entity, result.description)
```

For finite batches, `api.describe_many()` returns a tuple. For shell pipelines
use [JSON Lines](cli.md#stream-json-lines).

## Browse from a search hit

Search results retain both the wire representation and the source depth.
Continue browsing from the hit without guessing how many zeros to remove.

```python
hit = api.search("De Zeven Provincien Class").hits[0]
assert hit.source_depth == 5
for ship in api.children(hit).items:
    print(ship.value, ship.description)
```

The second choice is `2 F803 Tromp`, the ship from the wire example.
In an application, check the returned hits before selecting a class.

For cross-edition work, an edition identifies a data snapshot. Select the DIS
protocol version separately in your application. See the [API guide](api.md)
and [source provenance notes](provenance.md).
