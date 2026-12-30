"""A deliberately small policy for model-generated Trip Kitty adapters."""

import ast
import builtins

CALLS = {"original_read_rate", "dict", "type", "isinstance", "str"}
VALUES = CALLS | {"int", "bool"}
NODES = (ast.Assign, ast.If, ast.Return, ast.Name, ast.Load, ast.Store, ast.Constant, ast.Call, ast.Attribute,
         ast.Subscript, ast.Compare, ast.Is, ast.IsNot, ast.Eq, ast.NotEq, ast.In, ast.NotIn, ast.BoolOp,
         ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.IfExp, ast.Dict, ast.Tuple)


def split_docstring(body):
    found = (bool(body) and isinstance(body[0], ast.Expr)
             and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str))
    return found, body[1:] if found else body


def rejection(source, fields=("reference",)):
    if not isinstance(source, str):
        return "expected JSON code string"
    if len(source) > 1200 or len(source.splitlines()) > 15:
        return "adapter length limit"
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return "invalid Python syntax"
    module_doc, body = split_docstring(tree.body)
    if not body or not isinstance(body[0], ast.ImportFrom):
        return "not allowed: import"
    binding = body[0]
    if (binding.module != "reader" or binding.level != 1
            or [(alias.name, alias.asname) for alias in binding.names] != [("read_rate", "original_read_rate")]):
        return "not allowed: import"
    if len(body) != 2:
        return ("not allowed: import" if any(isinstance(node, (ast.Import, ast.ImportFrom)) for node in body[1:])
                else "expected one read_rate function")
    function = body[1]
    if (not isinstance(function, ast.FunctionDef) or function.name != "read_rate"
            or function.decorator_list or function.returns or getattr(function, "type_params", ())
            or ast.dump(function.args) != ast.dump(ast.parse("def f(payload): pass").body[0].args)):
        return "expected def read_rate(payload) without annotations or decorators"
    function_doc, statements = split_docstring(function.body)
    if module_doc and function_doc:
        return "only one docstring is allowed"
    nodes = [node for statement in statements for node in ast.walk(statement)]
    names = {"payload"} | {node.id for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)}
    if any(name.startswith("_") or name == "original_read_rate" or hasattr(builtins, name) for name in names):
        return "not allowed: private or reserved local name"
    original_called = False
    for node in nodes:
        if type(node) not in NODES:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                return "not allowed: import"
            return "not allowed: " + type(node).__name__
        if isinstance(node, ast.Name) and node.id not in names | VALUES:
            return "not allowed: name"
        if isinstance(node, ast.Attribute) and (node.attr != "get" or not isinstance(node.value, ast.Name)
                or node.value.id not in names):
            return "not allowed: attribute"
        if isinstance(node, ast.Subscript) and (not isinstance(node.value, ast.Name)
                or node.value.id not in names or not isinstance(node.slice, ast.Constant)
                or node.slice.value not in fields):
            return "not allowed: subscript"
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id not in CALLS:
                    return "not allowed: call"
                original_called |= node.func.id == "original_read_rate"
            elif not isinstance(node.func, ast.Attribute):
                return "not allowed: call"
    return None if original_called else "original reader must be called"


def accepted(source, fields=("reference",)):
    return rejection(source, fields) is None
