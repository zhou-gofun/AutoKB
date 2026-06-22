"""Visualize the AutoKB LangGraph pipeline."""

from autokb.pipeline.graph import compile_graph


def save_to_file(path: str = "pipeline_graph.png"):
    """Save the graph visualization to a PNG file."""
    graph = compile_graph()
    img_bytes = graph.get_graph().draw_mermaid_png()
    with open(path, "wb") as f:
        f.write(img_bytes)
    print(f"Saved to {path}")


def print_mermaid():
    """Print the Mermaid diagram source code."""
    graph = compile_graph()
    print(graph.get_graph().draw_mermaid())


def print_ascii():
    """Print ASCII representation of the graph."""
    graph = compile_graph()
    print(graph.get_graph().draw_ascii())


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Visualize AutoKB pipeline graph")
    parser.add_argument(
        "--format",
        choices=["png", "mermaid", "ascii"],
        default="png",
        help="Output format (default: png)",
    )
    parser.add_argument(
        "--output",
        default="pipeline_graph.png",
        help="Output file path for PNG format",
    )
    args = parser.parse_args()

    if args.format == "png":
        save_to_file(args.output)
    elif args.format == "mermaid":
        print_mermaid()
    elif args.format == "ascii":
        print_ascii()
