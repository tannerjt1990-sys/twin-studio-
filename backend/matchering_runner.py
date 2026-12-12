"""Process one reference master using an independently installed Matchering runtime."""
import sys


def main(target: str, reference: str, output: str) -> None:
    import matchering

    matchering.process(target=target, reference=reference, results=[matchering.pcm24(output)])


if __name__ == "__main__":
    main(*sys.argv[1:])
