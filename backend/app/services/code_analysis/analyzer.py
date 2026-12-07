import ast
import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple


SUPPORTED_PYTHON_EXTS = (".py",)
SUPPORTED_JS_TS_EXTS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")
SUPPORTED_SQL_EXTS = (".sql",)

_AUTH_KEYWORDS = ("auth", "current_user", "token", "verify", "permission", "require_role", "jwt", "session", "login")
_TODO_RE = re.compile(r"(?:#|//)\s*(TODO|FIXME|HACK|XXX|BUG)\b[:\s-]*(.*)$", re.IGNORECASE)
_JS_ROUTE_RE = re.compile(
    r"(?P<obj>\b(?:app|router|api|v1Router)\b)\.(?P<method>get|post|put|delete|patch)\(\s*['\"`](?P<path>[^'\"`]+)['\"`]\s*,?(?P<rest>[^\n\)]{0,180})",
    re.IGNORECASE,
)
_JS_EXPORT_FN_RE = re.compile(
    r"(?:export\s+(?:async\s+)?function\s+(?P<fn>[A-Za-z_][A-Za-z0-9_]*)|export\s+const\s+(?P<const>[A-Za-z_][A-Za-z0-9_]*)\s*=)",
    re.MULTILINE,
)
_JS_ENV_RE = re.compile(r"\b(?:process\.env|import\.meta\.env)\.([A-Z][A-Z0-9_]{1,64})\b")
_JS_TEST_RE = re.compile(r"\b(?:it|test)\(\s*['\"`]([^'\"`]+)['\"`]", re.MULTILINE)
_SQL_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(?P<table>[A-Za-z_][A-Za-z0-9_\.]*)[`\"]?\s*\((?P<body>[\s\S]*?)\)\s*;",
    re.IGNORECASE,
)
_SQL_FK_RE = re.compile(
    r"FOREIGN\s+KEY\s*\([`\"]?(?P<src>[A-Za-z_][A-Za-z0-9_]*)[`\"]?\)\s*REFERENCES\s+[`\"]?(?P<tbl>[A-Za-z_][A-Za-z0-9_]*)[`\"]?\s*\([`\"]?(?P<col>[A-Za-z_][A-Za-z0-9_]*)[`\"]?\)",
    re.IGNORECASE,
)


def is_supported_code_file(path: str) -> bool:
    low = (path or "").lower()
    return low.endswith(SUPPORTED_PYTHON_EXTS + SUPPORTED_JS_TS_EXTS + SUPPORTED_SQL_EXTS)


def _norm_fk(src_col: str, target_table: str, target_col: str = "id") -> Dict[str, Any]:
    raw = f"{target_table}.{target_col}"
    return {
        "source_column": src_col,
        "target_table": target_table,
        "target_column": target_col,
        "references": raw,
    }


def _unparse_safe(node: Optional[ast.AST]) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _const_str(node: Optional[ast.AST]) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _join_route_prefix(prefix: str, path: str) -> str:
    p1 = (prefix or "").strip()
    p2 = (path or "").strip()
    if not p1 or p1 == "/":
        return p2 if p2.startswith("/") else f"/{p2}"
    if not p2 or p2 == "/":
        return p1 if p1.startswith("/") else f"/{p1}"
    return f"/{p1.strip('/')}/{p2.strip('/')}"


def _is_test_file(path: str) -> bool:
    low = (path or "").lower().replace("\\", "/")
    base = low.rsplit("/", 1)[-1]
    return (
        "/tests/" in low
        or "/test/" in low
        or low.startswith("tests/")
        or base.startswith("test_")
        or base.endswith("_test.py")
        or ".test." in base
        or ".spec." in base
    )


def _extract_python_ast(file_path: str, content: str) -> Dict[str, Any]:
    """Static AST analysis for a single Python source or test file (never executes code)."""
    out: Dict[str, Any] = {
        "parsed": False,
        "imports": [],
        "functions": [],
        "classes": [],
        "routes": [],
        "router_prefixes": {},
        "included_routers": [],
        "models": [],
        "env_vars": [],
        "todos": [],
        "bare_excepts": [],
        "incomplete_stubs": [],
        "migration_info": None,
        "test_symbols": [],
        "test_paths": [],
        "test_count": 0,
    }

    for lineno, line in enumerate(content.splitlines(), start=1):
        m = _TODO_RE.search(line)
        if m:
            out["todos"].append({
                "file_path": file_path,
                "line_number": lineno,
                "tag": m.group(1).upper(),
                "text": (m.group(2) or "").strip() or line.strip(),
            })

    try:
        tree = ast.parse(content, filename=file_path)
        out["parsed"] = True
    except SyntaxError:
        return out

    # Detect local APIRouter prefixes in this file first
    router_prefixes: Dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fn_name = _unparse_safe(node.value.func)
            if fn_name.endswith("APIRouter") or fn_name.endswith("Blueprint"):
                prefix_val = ""
                for kw in node.value.keywords:
                    if kw.arg == "prefix" or kw.arg == "url_prefix":
                        prefix_val = _const_str(kw.value) or ""
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        router_prefixes[tgt.id] = prefix_val
    out["router_prefixes"] = router_prefixes

    # Detect alembic migration metadata
    if "alembic" in file_path.lower() or "/migrations/" in file_path.lower().replace("\\", "/"):
        rev_val = None
        down_val = None
        created_tables: List[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "revision":
                        rev_val = _const_str(node.value)
                    elif isinstance(tgt, ast.Name) and tgt.id == "down_revision":
                        down_val = _const_str(node.value)
            elif isinstance(node, ast.Call):
                cname = _unparse_safe(node.func)
                if cname in ("op.create_table", "create_table") and node.args:
                    tname = _const_str(node.args[0])
                    if tname:
                        created_tables.append(tname)
        out["migration_info"] = {
            "file_path": file_path,
            "revision": rev_val,
            "down_revision": down_val,
            "created_tables": created_tables,
        }

    # Walk AST top-level and class/function nodes
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                out["imports"].append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                out["imports"].append(node.module)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _process_python_function(node, file_path, router_prefixes, out, class_name=None)
        elif isinstance(node, ast.ClassDef):
            bases = [_unparse_safe(b) for b in node.bases]
            methods: List[str] = []
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append(sub.name)
                    _process_python_function(sub, file_path, router_prefixes, out, class_name=node.name)

            out["classes"].append({
                "name": node.name,
                "bases": bases,
                "methods": methods,
                "file_path": file_path,
                "line_number": node.lineno,
            })

            # Detect SQLAlchemy / ORM model class
            model_rec = _extract_python_orm_model(node, bases, file_path)
            if model_rec:
                out["models"].append(model_rec)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            cname = _unparse_safe(node.value.func)
            if cname.endswith(".include_router") and node.value.args:
                router_expr = _unparse_safe(node.value.args[0])
                inc_prefix = ""
                for kw in node.value.keywords:
                    if kw.arg == "prefix":
                        inc_prefix = _const_str(kw.value) or ""
                out["included_routers"].append({
                    "router": router_expr,
                    "prefix": inc_prefix,
                    "file_path": file_path,
                })

    # Scan full tree for env vars, bare excepts, and test assertions/URL strings
    is_test = _is_test_file(file_path)
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            out["bare_excepts"].append({
                "file_path": file_path,
                "line_number": node.lineno,
            })
        elif isinstance(node, ast.Call):
            fn_str = _unparse_safe(node.func)
            if fn_str in ("os.getenv", "os.environ.get", "getenv") and node.args:
                k = _const_str(node.args[0])
                if k and k not in out["env_vars"]:
                    out["env_vars"].append(k)
            if is_test:
                # Track tested symbols and route paths in test files
                base_call = fn_str.split(".")[-1]
                if base_call:
                    out["test_symbols"].append(base_call)
                for a in node.args:
                    s = _const_str(a)
                    if s and s.startswith("/"):
                        out["test_paths"].append(s)
        elif isinstance(node, ast.Subscript):
            val_str = _unparse_safe(node.value)
            if val_str == "os.environ":
                k = _const_str(node.slice)
                if k and k not in out["env_vars"]:
                    out["env_vars"].append(k)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "create table" in node.value.lower():
                out["models"].extend(_extract_sql_schemas(file_path, node.value))

    return out


def _process_python_function(
    fn: ast.AST,
    file_path: str,
    router_prefixes: Dict[str, str],
    out: Dict[str, Any],
    class_name: Optional[str],
) -> None:
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return

    full_name = f"{class_name}.{fn.name}" if class_name else fn.name
    if _is_test_file(file_path) and fn.name.startswith("test_"):
        out["test_count"] += 1
        out["test_symbols"].append(fn.name)

    # Check if incomplete stub
    body_stmts = [
        s for s in fn.body
        if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))
    ]
    is_stub = False
    if len(body_stmts) == 1:
        only = body_stmts[0]
        if isinstance(only, ast.Pass):
            is_stub = True
        elif isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
            is_stub = True
        elif isinstance(only, ast.Raise):
            exc_name = _unparse_safe(only.exc)
            if "NotImplementedError" in exc_name:
                is_stub = True

    if is_stub:
        out["incomplete_stubs"].append({
            "symbol": full_name,
            "file_path": file_path,
            "line_number": fn.lineno,
        })

    params: List[Dict[str, str]] = []
    deps: List[str] = []
    request_body: Dict[str, str] = {}
    auth_required = False

    all_args = list(fn.args.args) + list(fn.args.kwonlyargs)
    defaults = [None] * (len(fn.args.args) - len(fn.args.defaults)) + list(fn.args.defaults) + list(fn.args.kw_defaults)

    for arg, default_node in zip(all_args, defaults):
        if arg.arg in ("self", "cls"):
            continue
        ann = _unparse_safe(arg.annotation)
        def_str = _unparse_safe(default_node)
        if "Depends(" in def_str or "Security(" in def_str:
            deps.append(f"{arg.arg}: {def_str}")
            low_dep = f"{arg.arg} {def_str}".lower()
            if any(k in low_dep for k in _AUTH_KEYWORDS):
                auth_required = True
        elif ann and any(t in ann for t in ("Request", "Schema", "Create", "Update", "Payload", "In")) and "Session" not in ann:
            request_body[arg.arg] = ann
        elif arg.arg not in ("db", "request", "response"):
            params.append({"name": arg.arg, "type": ann or "Any"})

    response_model = _unparse_safe(fn.returns)

    # Error HTTP codes raised
    error_codes: List[int] = []
    for sub in ast.walk(fn):
        if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call):
            if "HTTPException" in _unparse_safe(sub.exc.func):
                for kw in sub.exc.keywords:
                    if kw.arg == "status_code" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, int):
                        if kw.value.value not in error_codes:
                            error_codes.append(kw.value.value)

    docstring = ast.get_docstring(fn) or ""

    out["functions"].append({
        "name": full_name,
        "file_path": file_path,
        "line_number": fn.lineno,
        "is_async": isinstance(fn, ast.AsyncFunctionDef),
        "is_stub": is_stub,
        "params": [p["name"] for p in params],
    })

    # Inspect decorators for FastAPI / Flask routes
    for dec in fn.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        dec_name = _unparse_safe(dec.func)
        parts = dec_name.split(".")
        if len(parts) < 2:
            continue
        obj_name, method_attr = parts[0], parts[-1].lower()
        if method_attr not in ("get", "post", "put", "delete", "patch", "route"):
            continue

        raw_path = _const_str(dec.args[0]) if dec.args else "/"
        if raw_path is None:
            raw_path = "/"

        # Check response_model keyword on decorator
        dec_resp = response_model
        methods_list = [method_attr.upper()]
        for kw in dec.keywords:
            if kw.arg == "response_model":
                dec_resp = _unparse_safe(kw.value) or dec_resp
            elif kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                methods_list = [(_const_str(el) or "GET").upper() for el in kw.value.elts]
            elif kw.arg == "dependencies":
                dep_txt = _unparse_safe(kw.value).lower()
                deps.append(f"decorator: {dep_txt}")
                if any(k in dep_txt for k in _AUTH_KEYWORDS):
                    auth_required = True

        if method_attr == "route" and methods_list == ["ROUTE"]:
            methods_list = ["GET"]

        router_prefix = router_prefixes.get(obj_name, "")
        full_path = _join_route_prefix(router_prefix, raw_path)

        for http_method in methods_list:
            out["routes"].append({
                "method": http_method,
                "raw_path": raw_path,
                "path": full_path,
                "router_object": obj_name,
                "handler": full_name,
                "file_path": file_path,
                "line_number": fn.lineno,
                "request_params": {"params": params, "dependencies": deps},
                "request_body": request_body,
                "response_structure": {"model": dec_resp or "JSONResponse", "errors": error_codes},
                "auth_required": auth_required,
                "dependencies": deps,
                "implementation_status": "PARTIALLY_IMPLEMENTED" if is_stub else "COMPLETED",
                "description": docstring.splitlines()[0][:240] if docstring else f"{full_name} handler in {file_path}:{fn.lineno}",
            })


def _extract_python_orm_model(cls_node: ast.ClassDef, bases: List[str], file_path: str) -> Optional[Dict[str, Any]]:
    table_name: Optional[str] = None
    columns: List[Dict[str, Any]] = []
    foreign_keys: List[Dict[str, Any]] = []
    relationships: List[str] = []
    indexes: List[str] = []

    for stmt in cls_node.body:
        if isinstance(stmt, ast.Assign):
            for tgt in stmt.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "__tablename__":
                    table_name = _const_str(stmt.value)
                elif isinstance(tgt, ast.Name) and isinstance(stmt.value, ast.Call):
                    call_name = _unparse_safe(stmt.value.func)
                    col_name = tgt.id
                    if call_name.endswith("Column") or call_name.endswith("mapped_column"):
                        col_info, fks, has_idx = _parse_sqlalchemy_column_call(col_name, stmt.value, "")
                        columns.append(col_info)
                        foreign_keys.extend(fks)
                        if has_idx:
                            indexes.append(col_name)
                    elif call_name.endswith("relationship"):
                        rel_target = _const_str(stmt.value.args[0]) if stmt.value.args else _unparse_safe(stmt.value)
                        relationships.append(f"{col_name} -> {rel_target}")
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            col_name = stmt.target.id
            type_hint = _unparse_safe(stmt.annotation)
            if isinstance(stmt.value, ast.Call):
                call_name = _unparse_safe(stmt.value.func)
                if call_name.endswith("mapped_column") or call_name.endswith("Column"):
                    col_info, fks, has_idx = _parse_sqlalchemy_column_call(col_name, stmt.value, type_hint)
                    columns.append(col_info)
                    foreign_keys.extend(fks)
                    if has_idx:
                        indexes.append(col_name)
                elif call_name.endswith("relationship"):
                    rel_target = _const_str(stmt.value.args[0]) if stmt.value.args else type_hint
                    relationships.append(f"{col_name} -> {rel_target}")
            elif type_hint.startswith("Mapped[") and table_name:
                columns.append({"name": col_name, "type": type_hint, "nullable": "Optional" in type_hint, "primary_key": False})

    is_model_base = any(any(tok in b for tok in ("Base", "Model", "SQLModel")) for b in bases)
    if not table_name and not (is_model_base and columns):
        return None

    return {
        "model_name": cls_node.name,
        "table_name": table_name or cls_node.name.lower() + "s",
        "file_path": file_path,
        "line_number": cls_node.lineno,
        "description": f"ORM model {cls_node.name} parsed via Python AST from {file_path}:{cls_node.lineno}",
        "columns": columns,
        "foreign_keys": foreign_keys,
        "relationships": relationships,
        "indexes": indexes,
    }


def _parse_sqlalchemy_column_call(col_name: str, call: ast.Call, type_hint: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]], bool]:
    col_type = type_hint or "Unknown"
    nullable = True
    primary_key = False
    has_index = False
    fks: List[Dict[str, Any]] = []

    if call.args:
        first_arg = call.args[0]
        first_str = _unparse_safe(first_arg)
        if not first_str.startswith("ForeignKey"):
            col_type = first_str

    for arg in call.args:
        if isinstance(arg, ast.Call) and _unparse_safe(arg.func).endswith("ForeignKey") and arg.args:
            fk_target = _const_str(arg.args[0])
            if fk_target:
                if "." in fk_target:
                    t_tbl, t_col = fk_target.split(".", 1)
                else:
                    t_tbl, t_col = fk_target, "id"
                fks.append(_norm_fk(col_name, t_tbl, t_col))

    for kw in call.keywords:
        if kw.arg == "primary_key" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            primary_key = True
            nullable = False
        elif kw.arg == "nullable" and isinstance(kw.value, ast.Constant):
            nullable = bool(kw.value.value)
        elif kw.arg == "index" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
            has_index = True

    return {
        "name": col_name,
        "type": col_type[:80],
        "nullable": nullable,
        "primary_key": primary_key,
    }, fks, has_index


def _extract_js_ts_signals(file_path: str, content: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "functions": [],
        "routes": [],
        "env_vars": [],
        "todos": [],
        "test_symbols": [],
        "test_paths": [],
        "test_count": 0,
    }

    is_test = _is_test_file(file_path)
    for lineno, line in enumerate(content.splitlines(), start=1):
        m = _TODO_RE.search(line)
        if m:
            out["todos"].append({
                "file_path": file_path,
                "line_number": lineno,
                "tag": m.group(1).upper(),
                "text": (m.group(2) or "").strip() or line.strip(),
            })

    for m in _JS_EXPORT_FN_RE.finditer(content):
        name = m.group("fn") or m.group("const")
        if name:
            line_no = content[: m.start()].count("\n") + 1
            out["functions"].append({
                "name": name,
                "file_path": file_path,
                "line_number": line_no,
                "is_async": "async" in m.group(0),
                "is_stub": False,
                "params": [],
            })

    for m in _JS_ENV_RE.finditer(content):
        key = m.group(1)
        if key not in out["env_vars"]:
            out["env_vars"].append(key)

    for m in _JS_ROUTE_RE.finditer(content):
        line_no = content[: m.start()].count("\n") + 1
        rest = m.group("rest") or ""
        auth_req = any(k in rest.lower() for k in _AUTH_KEYWORDS)
        out["routes"].append({
            "method": m.group("method").upper(),
            "raw_path": m.group("path"),
            "path": m.group("path"),
            "router_object": m.group("obj"),
            "handler": "routeHandler",
            "file_path": file_path,
            "line_number": line_no,
            "request_params": {},
            "request_body": {},
            "response_structure": {},
            "auth_required": auth_req,
            "dependencies": [],
            "implementation_status": "COMPLETED",
            "description": f"JS/TS route handler defined in {file_path}:{line_no}",
        })

    if is_test:
        for m in _JS_TEST_RE.finditer(content):
            out["test_count"] += 1
            out["test_symbols"].append(m.group(1))
        for p in re.findall(r"['\"`](/[^'\"`\s]+)['\"`]", content):
            out["test_paths"].append(p)

    return out


def _extract_sql_schemas(file_path: str, content: str) -> List[Dict[str, Any]]:
    schemas: List[Dict[str, Any]] = []
    for m in _SQL_CREATE_TABLE_RE.finditer(content):
        table = m.group("table").split(".")[-1]
        body = m.group("body") or ""
        line_no = content[: m.start()].count("\n") + 1
        columns: List[Dict[str, Any]] = []
        fks: List[Dict[str, Any]] = []

        for fk_m in _SQL_FK_RE.finditer(body):
            fks.append(_norm_fk(fk_m.group("src"), fk_m.group("tbl"), fk_m.group("col")))

        for raw_line in body.splitlines():
            stmt = raw_line.strip().rstrip(",")
            low = stmt.lower()
            if not stmt or low.startswith(("primary key", "foreign key", "constraint", "unique", "index", "--")):
                continue
            parts = stmt.split()
            if len(parts) >= 2:
                cname = parts[0].strip("`\"")
                ctype = parts[1].strip("`\"")
                columns.append({
                    "name": cname,
                    "type": ctype,
                    "nullable": "not null" not in low,
                    "primary_key": "primary key" in low,
                })
                ref_m = re.search(r"REFERENCES\s+[`\"]?([A-Za-z_][A-Za-z0-9_]*)[`\"]?\s*\([`\"]?([A-Za-z_][A-Za-z0-9_]*)[`\"]?\)", stmt, re.IGNORECASE)
                if ref_m:
                    fks.append(_norm_fk(cname, ref_m.group(1), ref_m.group(2)))

        schemas.append({
            "model_name": "".join(p.capitalize() for p in re.split(r"[^A-Za-z0-9]+", table) if p) or table,
            "table_name": table,
            "file_path": file_path,
            "line_number": line_no,
            "description": f"SQL DDL table `{table}` defined in {file_path}:{line_no}",
            "columns": columns,
            "foreign_keys": fks,
            "relationships": [],
            "indexes": [],
        })
    return schemas


def _parse_dependencies_from_manifests(files_by_path: Dict[str, str]) -> Dict[str, Any]:
    python_deps: List[Dict[str, str]] = []
    js_deps: Dict[str, str] = {}
    env_example_keys: List[str] = []

    for path, content in files_by_path.items():
        base = path.rsplit("/", 1)[-1].lower()
        if base == "requirements.txt":
            for raw in content.splitlines():
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                m = re.match(r"^([A-Za-z0-9_.-]+)(.*)$", line)
                if m:
                    python_deps.append({"name": m.group(1), "spec": (m.group(2) or "").strip(), "file": path})
        elif base == "package.json":
            try:
                pkg = json.loads(content)
                for sec in ("dependencies", "devDependencies"):
                    for k, v in (pkg.get(sec) or {}).items():
                        js_deps[k] = str(v)
            except Exception:
                pass
        elif base in (".env.example", ".env.template", ".env.sample"):
            for raw in content.splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k = line.split("=", 1)[0].strip()
                if k and k not in env_example_keys:
                    env_example_keys.append(k)

    return {
        "python_dependencies": python_deps,
        "js_dependencies": js_deps,
        "env_example_keys": env_example_keys,
    }


def analyze_repository_files(
    files_by_path: Dict[str, str],
    tree_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Hybrid deterministic repository static analyzer (Python AST + JS/TS parser + SQL DDL).
    Safely parses source code without executing any imported repository code.
    """
    tree_paths = tree_paths or list(files_by_path.keys())
    routes: List[Dict[str, Any]] = []
    schemas: List[Dict[str, Any]] = []
    functions: List[Dict[str, Any]] = []
    classes: List[Dict[str, Any]] = []
    todos: List[Dict[str, Any]] = []
    bare_excepts: List[Dict[str, Any]] = []
    incomplete_stubs: List[Dict[str, Any]] = []
    env_vars: List[str] = []
    migrations: List[Dict[str, Any]] = []
    all_imports: Set[str] = set()
    included_routers: List[Dict[str, Any]] = []

    tested_module_stems: Set[str] = set()
    tested_symbols: Set[str] = set()
    tested_paths: Set[str] = set()
    total_tests = 0
    analyzed_languages: Set[str] = set()
    unsupported_files_count = 0

    for path, content in files_by_path.items():
        if not content:
            continue
        low = path.lower()
        is_test = _is_test_file(path)

        if low.endswith(SUPPORTED_PYTHON_EXTS):
            analyzed_languages.add("Python")
            res = _extract_python_ast(path, content)
            functions.extend(res["functions"])
            classes.extend(res["classes"])
            routes.extend(res["routes"])
            schemas.extend(res["models"])
            todos.extend(res["todos"])
            bare_excepts.extend(res["bare_excepts"])
            incomplete_stubs.extend(res["incomplete_stubs"])
            included_routers.extend(res["included_routers"])
            if res["migration_info"]:
                migrations.append(res["migration_info"])
            for ev in res["env_vars"]:
                if ev not in env_vars:
                    env_vars.append(ev)
            for imp in res["imports"]:
                all_imports.add(imp)
                if is_test:
                    tested_module_stems.add(imp.split(".")[-1].lower())
                    tested_module_stems.add(imp.replace(".", "/").lower())
            if is_test:
                total_tests += res["test_count"]
                tested_symbols.update(s.lower() for s in res["test_symbols"])
                tested_paths.update(res["test_paths"])
        elif low.endswith(SUPPORTED_JS_TS_EXTS):
            analyzed_languages.add("JavaScript/TypeScript")
            res = _extract_js_ts_signals(path, content)
            functions.extend(res["functions"])
            routes.extend(res["routes"])
            todos.extend(res["todos"])
            for ev in res["env_vars"]:
                if ev not in env_vars:
                    env_vars.append(ev)
            if is_test:
                total_tests += res["test_count"]
                tested_symbols.update(s.lower() for s in res["test_symbols"])
                tested_paths.update(res["test_paths"])
        elif low.endswith(SUPPORTED_SQL_EXTS):
            analyzed_languages.add("SQL")
            schemas.extend(_extract_sql_schemas(path, content))
        else:
            if "." in path.rsplit("/", 1)[-1]:
                unsupported_files_count += 1

    # Apply cross-file include_router prefixes where matched by filename stem
    for inc in included_routers:
        prefix = inc.get("prefix") or ""
        if not prefix:
            continue
        router_ref = (inc.get("router") or "").split(".")[0].replace("_router", "").lower()
        for r in routes:
            stem = r["file_path"].rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
            if router_ref and (router_ref == stem or router_ref in stem):
                if not r["path"].startswith(prefix):
                    r["path"] = _join_route_prefix(prefix, r["path"])

    # Determine test coverage per file and per route using both filename/stem AND test imports/calls
    all_test_files = [p for p in tree_paths if _is_test_file(p)]
    file_test_coverage: Dict[str, str] = {}
    for path in files_by_path.keys():
        if _is_test_file(path):
            file_test_coverage[path] = "TEST_FILE"
            continue
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
        matching_tree_test = any(stem in tp.lower() for tp in all_test_files)
        imported_in_tests = stem in tested_module_stems or any(path.lower().endswith(m) for m in tested_module_stems)
        if matching_tree_test or imported_in_tests:
            file_test_coverage[path] = "COVERED"
        elif total_tests > 0 and any(fn["file_path"] == path and fn["name"].lower() in tested_symbols for fn in functions):
            file_test_coverage[path] = "PARTIALLY_TESTED"
        elif total_tests > 0:
            file_test_coverage[path] = "INDIRECT_SUITE_ONLY"
        else:
            file_test_coverage[path] = "MISSING_TESTS"

    for r in routes:
        r_path = r["path"]
        f_cov = file_test_coverage.get(r["file_path"], "MISSING_TESTS")
        if r_path in tested_paths or r["raw_path"] in tested_paths or r["handler"].lower() in tested_symbols:
            r["test_coverage_status"] = "COVERED"
        elif f_cov == "COVERED":
            r["test_coverage_status"] = "PARTIALLY_TESTED"
        else:
            r["test_coverage_status"] = "MISSING_TESTS"

    # Link migration scripts to matching schemas cleanly (never assign unrelated migration to every table)
    mig_files = [p for p in tree_paths if "alembic/versions/" in p.lower() or "/migrations/" in p.lower()]
    for s in schemas:
        tbl_low = (s.get("table_name") or "").lower()
        matched_mig = None
        for mig in migrations:
            if any(tbl_low == ct.lower() for ct in mig.get("created_tables", [])):
                matched_mig = mig["file_path"].rsplit("/", 1)[-1]
                break
        if not matched_mig and mig_files and tbl_low:
            for mp in mig_files:
                if tbl_low in mp.lower():
                    matched_mig = mp.rsplit("/", 1)[-1]
                    break
        s["migration_script"] = matched_mig

    manifests = _parse_dependencies_from_manifests(files_by_path)
    py_dep_names = {d["name"].lower() for d in manifests["python_dependencies"]} | {i.split(".")[0].lower() for i in all_imports}
    js_dep_names = {k.lower() for k in manifests["js_dependencies"].keys()}

    architecture_layers: List[str] = []
    if routes or any(d in py_dep_names for d in ("fastapi", "flask", "django", "starlette")) or any(d in js_dep_names for d in ("express", "fastify")):
        architecture_layers.append("Backend REST API Layer")
    if schemas or any(d in py_dep_names for d in ("sqlalchemy", "alembic", "psycopg2", "pymongo", "prisma")):
        architecture_layers.append("Database & Persistence Layer")
    if any(d in js_dep_names for d in ("react", "vue", "svelte", "vite", "next")):
        architecture_layers.append("Frontend SPA / UI Layer")
    if any(d in py_dep_names for d in ("sklearn", "scikit-learn", "torch", "transformers", "nltk", "spacy", "xgboost", "tensorflow", "joblib")):
        architecture_layers.append("ML / NLP Training & Inference Pipeline")
    if any(p.rsplit("/", 1)[-1].lower() in ("dockerfile", "dockerfile.backend", "render.yaml", "vercel.json", "railway.json") or ".github/workflows" in p.lower() for p in tree_paths):
        architecture_layers.append("Containerization & Cloud Deployment")
    if all_test_files or total_tests > 0:
        architecture_layers.append(f"Automated Test Suite ({max(total_tests, len(all_test_files))} test definitions/files)")

    return {
        "analyzed_files_count": len(files_by_path),
        "analyzed_languages": sorted(analyzed_languages),
        "unsupported_files_count": unsupported_files_count,
        "api_endpoints": routes,
        "schema_records": schemas,
        "functions": functions[:120],
        "classes": classes[:80],
        "todos": todos[:60],
        "bare_excepts": bare_excepts[:40],
        "incomplete_stubs": incomplete_stubs[:40],
        "env_vars": env_vars,
        "env_example_keys": manifests["env_example_keys"],
        "python_dependencies": manifests["python_dependencies"],
        "js_dependencies": manifests["js_dependencies"],
        "migrations": migrations,
        "test_files": all_test_files[:50],
        "total_test_definitions": total_tests,
        "file_test_coverage": file_test_coverage,
        "architecture_layers": architecture_layers,
    }
