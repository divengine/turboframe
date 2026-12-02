"""A program with a bug: the average of an empty group divides by zero. Open it with
examples/debugger/post_mortem.py to see where, and with which values."""


def average(values):
    total = sum(values)
    count = len(values)
    return total / count


def report(groups):
    lines = []
    for name, values in groups.items():
        lines.append(f"{name}: {average(values):.2f}")
    return lines


def main():
    groups = {"mornings": [12, 15, 11], "evenings": [20, 18], "nights": []}
    print("\n".join(report(groups)))


if __name__ == "__main__":
    main()
