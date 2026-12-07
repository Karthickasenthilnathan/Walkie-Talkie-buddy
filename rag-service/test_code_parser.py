from app.services.code_parser import (
    parse_source,
    get_node_text,
    collect_parse_issues,
    walk_named_nodes,
)


source = """
class Calculator:
    def add(self, a, b):
        return a + b

    def subtract(self, a, b):
        return a - b
"""

parsed = parse_source("calculator.py", source)

print("Language:", parsed.language)
print("Has syntax errors:", parsed.has_errors)

print("\nAST:")
print(parsed.root)

print("\nNamed structures:")

for node in walk_named_nodes(parsed.root):
    if node.type in ("class_definition", "function_definition"):
        print(
            node.type,
            get_node_text(node, parsed.source_bytes).splitlines()[0],
            f"Lines {node.start_point.row + 1}-{node.end_point.row + 1}",
        )

print("\nParse issues:", collect_parse_issues(parsed))