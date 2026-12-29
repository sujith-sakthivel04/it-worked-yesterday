"""A deliberately small policy for model-generated Trip Kitty adapters."""

import ast

ALLOWED_NAMES = {"payload", "data", "value", "reference", "ref", "original_read_rate", "dict", "type",
                 "isinstance", "str", "int", "bool"}
CALLS = {"original_read_rate", "dict", "type", "isinstance", "str"}
NODES = (ast.Assign, ast.If, ast.Return, ast.Name, ast.Load, ast.Store, ast.Constant, ast.Call, ast.Attribute,
         ast.Subscript, ast.Compare, ast.Is, ast.IsNot, ast.Eq, ast.NotEq, ast.BoolOp, ast.And, ast.Or,
         ast.UnaryOp, ast.Not, ast.IfExp, ast.Dict, ast.Tuple)


def accepted(source):
    if not isinstance(source, str) or len(source) > 1200 or len(source.splitlines()) > 15:
        return False
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return False
    if len(tree.body) != 2:
        return False
    binding, function = tree.body
    if (not isinstance(binding, ast.ImportFrom) or binding.module != "reader" or binding.level != 1
            or [(alias.name, alias.asname) for alias in binding.names] != [("read_rate", "original_read_rate")]
            or not isinstance(function, ast.FunctionDef) or function.name != "read_rate"
            or function.decorator_list or function.returns or function.type_params
            or ast.dump(function.args) != ast.dump(ast.parse("def f(payload): pass").body[0].args)):
        return False
    original_called = False
    for statement in function.body:
        for node in ast.walk(statement):
            if type(node) not in NODES:
                return False
            if isinstance(node, ast.Name) and (node.id not in ALLOWED_NAMES or
                    (isinstance(node.ctx, ast.Store) and node.id not in {"payload", "data", "value", "reference", "ref"})):
                return False
            if isinstance(node, ast.Attribute) and (node.attr != "get" or not isinstance(node.value, ast.Name)
                    or node.value.id not in {"payload", "data"}):
                return False
            if isinstance(node, ast.Subscript) and (not isinstance(node.value, ast.Name)
                    or node.value.id not in {"payload", "data"} or not isinstance(node.slice, ast.Constant)
                    or node.slice.value != "reference"):
                return False
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    if node.func.id not in CALLS:
                        return False
                    original_called |= node.func.id == "original_read_rate"
                elif not isinstance(node.func, ast.Attribute):
                    return False
    return original_called
