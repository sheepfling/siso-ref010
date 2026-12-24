"""Run from the checkout with `python -m examples.api_usage` after installation."""

from siso_ref010 import SisoRef010API


def main() -> None:
    api = SisoRef010API()
    print(f"Edition: {api.info().data_version}")

    # A decoder can pass its seven integer fields directly.
    aircraft = api.describe((1, 2, 225, 1, 3, 3, 4))
    print(f"{aircraft.entity}: {aircraft.description} ({aircraft.status.value})")

    # Start with a prefix when the last field is missing.
    print("Available F-16C variants:")
    for choice in api.children((1, 2, 225, 1, 3, 3)).items:
        print(f"  {choice.value}: {choice.description}")

    # A name search gives you the code. Check how much of it matched.
    for hit in api.search("F803 Tromp").hits:
        ship = api.describe(hit.entity)
        print(f"{ship.entity}: {ship.display_description} ({ship.matched_depth}/7 fields matched)")

    # Read an eight-byte Entity Type field from a packet.
    wire = bytes.fromhex("010200e101030304")
    print(f"From bytes: {api.describe_bytes(wire).description}")


if __name__ == "__main__":
    main()
