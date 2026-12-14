import ast
import hashlib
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
_SQL_CREATE_TABLE_HEADER_RE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(?P<table>[A-Za-z_][A-Za-z0-9_\.]*)[`\"]?\s*\(",
    re.IGNORECASE,
)
_SQL_FK_RE = re.compile(
    r"FOREIGN\s+KEY\s*\([`\"]?(?P<src>[A-Za-z_][A-Za-z0-9_]*)[`\"]?\)\s*REFERENCES\s+[`\"]?(?P<tbl>[A-Za-z_][A-Za-z0-9_]*)[`\"]?\s*\([`\"]?(?P<col>[A-Za-z_][A-Za-z0-9_]*)[`\"]?\)",
    re.IGNORECASE,
)
_SQL_TABLE_OP_RE = re.compile(
    r"\b(?:(?P<read>SELECT\s+[\s\S]{1,160}?\s+FROM)|(?P<write>INSERT\s+INTO|UPDATE|DELETE\s+FROM|CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE))\s+[`\"]?(?P<table>[A-Za-z_][A-Za-z0-9_]*)[`\"]?",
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
        "import_details": [],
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
        "ml_artifacts_referenced": [],
        "datasets_referenced": [],
        "db_engines": [],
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
                out["import_details"].append({"module": alias.name, "names": [], "level": 0})
        elif isinstance(node, ast.ImportFrom):
            mod_name = node.module or ""
            names = [a.name for a in node.names if a.name]
            if mod_name:
                out["imports"].append(mod_name)
            out["import_details"].append({"module": mod_name, "names": names, "level": node.level or 0})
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
            val_low = node.value.lower()
            if "create table" in val_low:
                out["models"].extend(_extract_sql_schemas(file_path, node.value))
            if any(ext in val_low for ext in (".pkl", ".joblib", ".pt", ".pth", ".onnx", ".h5", ".safetensors")):
                m_art = re.search(r"([A-Za-z0-9_./\\-]+\.(?:pkl|joblib|pt|pth|onnx|h5|safetensors))", node.value, re.I)
                if m_art and m_art.group(1) not in out["ml_artifacts_referenced"]:
                    out["ml_artifacts_referenced"].append(m_art.group(1))
            if any(ext in val_low for ext in (".csv", ".parquet", ".jsonl")):
                m_ds = re.search(r"([A-Za-z0-9_./\\-]+\.(?:csv|parquet|jsonl))", node.value, re.I)
                if m_ds and m_ds.group(1) not in out["datasets_referenced"]:
                    out["datasets_referenced"].append(m_ds.group(1))
        elif isinstance(node, ast.JoinedStr):
            joined_static = "".join(
                str(v.value) for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)
            )
            if "create table" in joined_static.lower():
                out["models"].extend(_extract_sql_schemas(file_path, joined_static))

    # Detect database connection libraries statically
    imp_low = {m.lower() for m in out["imports"]}
    if "sqlite3" in imp_low or "sqlite" in content.lower():
        out["db_engines"].append("SQLite")
    if any(k in imp_low for k in ("sqlalchemy", "sqlmodel", "databases", "psycopg2", "asyncpg")):
        out["db_engines"].append("SQLAlchemy / Relational SQL")
    if "pymongo" in imp_low or "motor" in imp_low:
        out["db_engines"].append("MongoDB")
    if "redis" in imp_low:
        out["db_engines"].append("Redis")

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

    # Error HTTP codes raised, called functions, and referenced DB tables inside function body
    error_codes: List[int] = []
    called_functions: List[str] = []
    read_tables: List[str] = []
    write_tables: List[str] = []
    for sub in ast.walk(fn):
        if isinstance(sub, ast.Raise) and isinstance(sub.exc, ast.Call):
            if "HTTPException" in _unparse_safe(sub.exc.func):
                for kw in sub.exc.keywords:
                    if kw.arg == "status_code" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, int):
                        if kw.value.value not in error_codes:
                            error_codes.append(kw.value.value)
        elif isinstance(sub, ast.Call):
            callee = _unparse_safe(sub.func)
            short_callee = callee.split(".")[-1] if callee else ""
            if short_callee and short_callee not in called_functions and len(called_functions) < 25:
                if short_callee not in ("print", "len", "str", "int", "float", "dict", "list", "set", "tuple", "isinstance", "getattr", "setattr", "get", "append", "extend", "strip", "lower", "upper", "split", "join", "format", "dumps", "loads", "HTTPException", "Depends", "Query", "Body", "File", "Form"):
                    called_functions.append(short_callee)
            # Detect SQLAlchemy db.query(Model)
            if callee.endswith(".query") and sub.args:
                tbl_arg = _unparse_safe(sub.args[0])
                if tbl_arg and tbl_arg not in read_tables:
                    read_tables.append(tbl_arg)
            elif callee.endswith(".add") and sub.args and isinstance(sub.args[0], ast.Call):
                add_cls = _unparse_safe(sub.args[0].func)
                if add_cls and add_cls not in write_tables:
                    write_tables.append(add_cls)
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            for sm in _SQL_TABLE_OP_RE.finditer(sub.value):
                tname = sm.group("table")
                if not tname:
                    continue
                if sm.group("read") and tname not in read_tables:
                    read_tables.append(tname)
                if sm.group("write") and tname not in write_tables:
                    write_tables.append(tname)

    docstring = ast.get_docstring(fn) or ""

    out["functions"].append({
        "name": full_name,
        "file_path": file_path,
        "line_number": fn.lineno,
        "is_async": isinstance(fn, ast.AsyncFunctionDef),
        "is_stub": is_stub,
        "params": [p["name"] for p in params],
        "called_functions": called_functions[:12],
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
                "called_functions": called_functions[:12],
                "reads_tables": read_tables[:8],
                "writes_tables": write_tables[:8],
                "database_tables": list(dict.fromkeys([*read_tables, *write_tables]))[:10],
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


def _extract_go_signals(file_path: str, content: str) -> Dict[str, Any]:
    """Static regex extraction for Go source files (no code execution)."""
    out: Dict[str, Any] = {
        "functions": [],
        "routes": [],
        "env_vars": [],
        "todos": [],
        "db_engines": [],
        "imports": [],
        "test_symbols": [],
        "test_count": 0,
    }
    is_test = _is_test_file(file_path) or file_path.lower().endswith("_test.go")

    for lineno, line in enumerate(content.splitlines(), start=1):
        m = _TODO_RE.search(line)
        if m:
            out["todos"].append({
                "file_path": file_path,
                "line_number": lineno,
                "tag": m.group(1).upper(),
                "text": (m.group(2) or "").strip() or line.strip(),
            })

    for m in re.finditer(r'^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(', content, re.MULTILINE):
        fn_name = m.group(1)
        line_no = content[: m.start()].count("\n") + 1
        out["functions"].append({
            "name": fn_name,
            "file_path": file_path,
            "line_number": line_no,
            "is_async": False,
            "is_stub": False,
            "params": [],
        })
        if is_test and fn_name.startswith("Test"):
            out["test_count"] += 1
            out["test_symbols"].append(fn_name)

    for m in re.finditer(r'\.\s*(GET|POST|PUT|DELETE|PATCH|HandleFunc|Handle)\s*\(\s*"([^"]+)"(?:\s*,\s*([A-Za-z0-9_.]+))?', content):
        raw_method = m.group(1).upper()
        method = "ANY" if raw_method in ("HANDLEFUNC", "HANDLE") else raw_method
        line_no = content[: m.start()].count("\n") + 1
        line_text = content.splitlines()[line_no - 1] if line_no <= len(content.splitlines()) else ""
        if method == "ANY":
            mm = re.search(r'\.Methods\(\s*"(GET|POST|PUT|DELETE|PATCH)"', line_text, re.I)
            if mm:
                method = mm.group(1).upper()
        handler = m.group(3) or "httpHandler"
        out["routes"].append({
            "method": method,
            "raw_path": m.group(2),
            "path": m.group(2),
            "router_object": "go_router",
            "handler": handler,
            "file_path": file_path,
            "line_number": line_no,
            "request_params": {},
            "request_body": {},
            "response_structure": {},
            "auth_required": any(k in line_text.lower() for k in _AUTH_KEYWORDS),
            "dependencies": [],
            "implementation_status": "COMPLETED",
            "description": f"Go HTTP handler `{handler}` defined in {file_path}:{line_no}",
        })

    for m in re.finditer(r'os\.(?:Getenv|LookupEnv)\(\s*"([A-Za-z_][A-Za-z0-9_]*)"\s*\)', content):
        key = m.group(1)
        if key not in out["env_vars"]:
            out["env_vars"].append(key)

    for imp in re.findall(r'"([A-Za-z0-9_./-]+)"', content):
        if "/" in imp or imp in ("os", "net/http", "database/sql"):
            out["imports"].append(imp)

    low = content.lower()
    if "database/sql" in low or "lib/pq" in low or "pgx" in low:
        out["db_engines"].append("PostgreSQL / Go database/sql")
    if "gorm.io/gorm" in low:
        out["db_engines"].append("GORM / Relational SQL")
    if "go-redis" in low:
        out["db_engines"].append("Redis")
    if "mongo-driver" in low:
        out["db_engines"].append("MongoDB")
    return out


def _extract_java_signals(file_path: str, content: str) -> Dict[str, Any]:
    """Static regex extraction for Java / Spring Boot / JAX-RS files (no code execution)."""
    out: Dict[str, Any] = {
        "classes": [],
        "functions": [],
        "routes": [],
        "models": [],
        "env_vars": [],
        "todos": [],
        "db_engines": [],
        "imports": [],
        "test_symbols": [],
        "test_count": 0,
    }
    lines = content.splitlines()
    for lineno, line in enumerate(lines, start=1):
        m = _TODO_RE.search(line)
        if m:
            out["todos"].append({
                "file_path": file_path,
                "line_number": lineno,
                "tag": m.group(1).upper(),
                "text": (m.group(2) or "").strip() or line.strip(),
            })

    for imp in re.findall(r'^\s*import\s+([A-Za-z0-9_.*]+)\s*;', content, re.MULTILINE):
        out["imports"].append(imp)

    class_prefix = ""
    cls_req_m = re.search(
        r'@RequestMapping\s*\(\s*(?:value\s*=\s*|path\s*=\s*)?["\']([^"\']+)["\'][^)]*\)\s*(?:public\s+)?class\b',
        content,
        re.MULTILINE,
    )
    if cls_req_m:
        class_prefix = cls_req_m.group(1)

    for m in re.finditer(r'(?:public|protected|private)?\s*(?:abstract|final)?\s*(class|interface|record|enum)\s+([A-Za-z_][A-Za-z0-9_]*)', content):
        line_no = content[: m.start()].count("\n") + 1
        cls_name = m.group(2)
        out["classes"].append({
            "name": cls_name,
            "file_path": file_path,
            "line_number": line_no,
            "bases": [],
            "methods": [],
            "docstring": f"Java {m.group(1)} {cls_name}",
        })

    # Spring @GetMapping / @PostMapping / etc.
    spring_re = re.compile(
        r'@(GetMapping|PostMapping|PutMapping|DeleteMapping|PatchMapping|RequestMapping)\s*(?:\(\s*(?:value\s*=\s*|path\s*=\s*)?["\']([^"\']*)["\'][^)]*\))?\s*(?:\n\s*@\w+[^\n]*)*\s*\n\s*(?:public|protected|private)?\s*[A-Za-z0-9_<>\[\],\s]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(',
        re.MULTILINE,
    )
    ann_to_method = {
        "GetMapping": "GET",
        "PostMapping": "POST",
        "PutMapping": "PUT",
        "DeleteMapping": "DELETE",
        "PatchMapping": "PATCH",
        "RequestMapping": "GET",
    }
    for m in spring_re.finditer(content):
        ann = m.group(1)
        sub_path = m.group(2) or "/"
        handler = m.group(3)
        line_no = content[: m.start()].count("\n") + 1
        # Avoid duplicating class-level @RequestMapping matched earlier
        if ann == "RequestMapping" and sub_path == class_prefix and handler == "class":
            continue
        full_path = _join_route_prefix(class_prefix, sub_path)
        out["routes"].append({
            "method": ann_to_method.get(ann, "GET"),
            "raw_path": sub_path,
            "path": full_path,
            "router_object": "spring_controller",
            "handler": handler,
            "file_path": file_path,
            "line_number": line_no,
            "request_params": {},
            "request_body": {},
            "response_structure": {},
            "auth_required": any(k in content.lower() for k in ("@preauthorize", "@secured", "spring.security", "securitycontext")),
            "dependencies": [],
            "implementation_status": "COMPLETED",
            "description": f"Spring endpoint `{handler}` defined in {file_path}:{line_no}",
        })

    # JPA @Entity / @Table detection
    if "@Entity" in content:
        tbl_m = re.search(r'@Table\s*\(\s*name\s*=\s*["\']([^"\']+)["\']', content)
        cls_m = re.search(r'class\s+([A-Za-z_][A-Za-z0-9_]*)', content)
        if cls_m:
            model_name = cls_m.group(1)
            table_name = tbl_m.group(1) if tbl_m else model_name.lower() + "s"
            out["models"].append({
                "model_name": model_name,
                "table_name": table_name,
                "file_path": file_path,
                "line_number": content[: cls_m.start()].count("\n") + 1,
                "description": f"JPA @Entity `{model_name}` mapped to table `{table_name}` in {file_path}",
                "columns": [],
                "foreign_keys": [],
                "relationships": [],
                "indexes": [],
            })
            out["db_engines"].append("JPA / Hibernate Relational SQL")

    for m in re.finditer(r'System\.getenv\(\s*"([A-Za-z_][A-Za-z0-9_]*)"\s*\)', content):
        key = m.group(1)
        if key not in out["env_vars"]:
            out["env_vars"].append(key)

    if "@Test" in content:
        out["test_count"] += content.count("@Test")
        for m in re.finditer(r'@Test[^\n]*\n\s*(?:public\s+)?void\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(', content):
            out["test_symbols"].append(m.group(1))

    low = content.lower()
    if "jdbc" in low or "spring.datasource" in low:
        out["db_engines"].append("JDBC / Relational SQL")
    if "mongorepository" in low or "mongodb" in low:
        out["db_engines"].append("MongoDB")
    if "redis" in low:
        out["db_engines"].append("Redis")
    return out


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
    seen_tables: Set[str] = set()
    for m in _SQL_CREATE_TABLE_HEADER_RE.finditer(content):
        table = m.group("table").split(".")[-1]
        if table.lower() in seen_tables:
            continue
        start_paren = m.end() - 1
        depth = 0
        end_paren = -1
        for pos in range(start_paren, len(content)):
            ch = content[pos]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    end_paren = pos
                    break
        if end_paren <= start_paren:
            continue
        body = content[start_paren + 1: end_paren]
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

        seen_tables.add(table.lower())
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
    seen_py: Set[str] = set()
    js_deps: Dict[str, str] = {}
    go_deps: List[Dict[str, str]] = []
    java_deps: List[Dict[str, str]] = []
    env_example_keys: List[str] = []
    manifest_files: List[str] = []

    for path, content in files_by_path.items():
        base = path.rsplit("/", 1)[-1].lower()
        if base == "requirements.txt":
            manifest_files.append(path)
            for raw in content.splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or line.startswith("-"):
                    continue
                m = re.match(r"^([A-Za-z0-9_.-]+)(.*)$", line)
                if m:
                    pkg_name = m.group(1)
                    seen_py.add(pkg_name.lower())
                    python_deps.append({"name": pkg_name, "spec": (m.group(2) or "").strip(), "file": path})
        elif base == "pyproject.toml":
            manifest_files.append(path)
            in_deps = False
            for raw in content.splitlines():
                line = raw.strip()
                if re.match(r"^dependencies\s*=\s*\[", line) or line.lower().startswith("[tool.poetry.dependencies]"):
                    in_deps = True
                    continue
                if in_deps and (line.startswith("]") or (line.startswith("[") and "dependencies" not in line.lower())):
                    in_deps = False
                    continue
                if in_deps and line and not line.startswith("#"):
                    m_dep = re.match(r'^["\']?([A-Za-z0-9_.-]+)', line)
                    if m_dep:
                        pkg_name = m_dep.group(1)
                        if pkg_name.lower() != "python" and pkg_name.lower() not in seen_py:
                            seen_py.add(pkg_name.lower())
                            python_deps.append({"name": pkg_name, "spec": line[:60], "file": path})
        elif base == "package.json":
            manifest_files.append(path)
            try:
                pkg = json.loads(content)
                for sec in ("dependencies", "devDependencies"):
                    for k, v in (pkg.get(sec) or {}).items():
                        js_deps[k] = str(v)
            except Exception:
                pass
        elif base == "go.mod":
            manifest_files.append(path)
            for m in re.finditer(r'^\s*(?:require\s+)?([A-Za-z0-9_./-]+)\s+(v[0-9][^\s]+)', content, re.MULTILINE):
                go_deps.append({"name": m.group(1), "version": m.group(2), "file": path})
        elif base == "pom.xml":
            manifest_files.append(path)
            for m in re.finditer(r'<artifactId>\s*([A-Za-z0-9_.-]+)\s*</artifactId>', content):
                art = m.group(1)
                if art not in [d["name"] for d in java_deps]:
                    java_deps.append({"name": art, "file": path})
        elif base in ("build.gradle", "build.gradle.kts"):
            manifest_files.append(path)
            for m in re.finditer(r'(?:implementation|api|compileOnly|testImplementation)\s*\(?\s*["\']([^"\']+)["\']', content):
                java_deps.append({"name": m.group(1), "file": path})
        elif base in (".env.example", ".env.template", ".env.sample"):
            manifest_files.append(path)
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
        "go_dependencies": go_deps,
        "java_dependencies": java_deps,
        "env_example_keys": env_example_keys,
        "manifest_files": manifest_files,
    }


def _resolve_internal_python_import(source_file: str, mod_name: str, level: int, tree_paths_set: Set[str], stem_map: Dict[str, List[str]]) -> Optional[str]:
    """Resolves a Python import statement to a repository source path if internal."""
    if not mod_name and level == 0:
        return None
    parts = [p for p in mod_name.split(".") if p]
    if level > 0:
        src_dir_parts = source_file.replace("\\", "/").split("/")[:-1]
        up = max(0, len(src_dir_parts) - (level - 1))
        base_parts = src_dir_parts[:up] + parts
        cand = "/".join(base_parts)
        for suffix in (".py", "/__init__.py"):
            if f"{cand}{suffix}" in tree_paths_set:
                return f"{cand}{suffix}"

    dotted_path = "/".join(parts)
    if dotted_path:
        for prefix in ("", "backend/", "src/", "app/"):
            for suffix in (".py", "/__init__.py"):
                candidate = f"{prefix}{dotted_path}{suffix}"
                if candidate in tree_paths_set:
                    return candidate
        leaf = parts[-1].lower()
        cands = stem_map.get(leaf) or []
        if len(cands) == 1:
            return cands[0]
        # Prefer top-level matching module if multiple
        for c in cands:
            if c.lower() == f"{leaf}.py":
                return c
    return None


def _extract_deployment_configs(files_by_path: Dict[str, str], tree_paths: List[str]) -> List[Dict[str, Any]]:
    """Extracts cloud deployment and CI/CD architecture targets without fabricating entries."""
    deployments: List[Dict[str, Any]] = []
    for path in tree_paths:
        low = path.replace("\\", "/").lower()
        base = low.rsplit("/", 1)[-1]
        content = files_by_path.get(path, "")
        if base == "vercel.json":
            targets: List[str] = []
            framework = None
            try:
                parsed = json.loads(content) if content else {}
                framework = parsed.get("framework")
                for rw in parsed.get("rewrites") or []:
                    dest = rw.get("destination")
                    if dest:
                        targets.append(str(dest).split("?")[0].lstrip("/"))
                for rt in parsed.get("routes") or []:
                    dest = rt.get("dest")
                    if dest:
                        targets.append(str(dest).split("?")[0].lstrip("/"))
            except Exception:
                pass
            deployments.append({
                "id": f"deploy:{path}",
                "name": "Vercel Deployment",
                "platform": "Vercel",
                "file_path": path,
                "framework": framework or "Serverless / SPA",
                "entry_targets": list(dict.fromkeys(targets))[:8],
                "details": f"Configured via {path}" + (f" (framework: {framework})" if framework else ""),
            })
        elif base in ("render.yaml", "railway.json"):
            platform = "Render" if base == "render.yaml" else "Railway"
            deployments.append({
                "id": f"deploy:{path}",
                "name": f"{platform} Service Config",
                "platform": platform,
                "file_path": path,
                "framework": "Docker / Web Service",
                "entry_targets": [],
                "details": f"Cloud service manifest in {path}",
            })
        elif base.startswith("dockerfile"):
            exposed = re.findall(r"^\s*EXPOSE\s+(\d+)", content or "", re.MULTILINE | re.I)
            base_img = re.search(r"^\s*FROM\s+([^\s]+)", content or "", re.MULTILINE | re.I)
            deployments.append({
                "id": f"deploy:{path}",
                "name": f"Docker Container ({base})",
                "platform": "Docker",
                "file_path": path,
                "framework": base_img.group(1) if base_img else "Container",
                "entry_targets": [f"port:{p}" for p in exposed],
                "details": f"Container definition in {path}" + (f" (base: {base_img.group(1)})" if base_img else ""),
            })
        elif ".github/workflows/" in low and low.endswith((".yml", ".yaml")):
            deployments.append({
                "id": f"deploy:{path}",
                "name": f"GitHub Actions ({base})",
                "platform": "GitHub Actions",
                "file_path": path,
                "framework": "CI/CD Workflow",
                "entry_targets": [],
                "details": f"Automated workflow in {path}",
            })
        elif base in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            svc_names = re.findall(r"^\s{2}([A-Za-z0-9_-]+)\s*:", content or "", re.MULTILINE)
            ports = re.findall(r'["\']?(\d{2,5}:\d{2,5})["\']?', content or "")
            deployments.append({
                "id": f"deploy:{path}",
                "name": "Docker Compose Stack",
                "platform": "Docker Compose",
                "file_path": path,
                "framework": f"Services: {', '.join(svc_names[:6])}" if svc_names else "Multi-container Stack",
                "entry_targets": list(dict.fromkeys([f"port:{p}" for p in ports]))[:8],
                "details": f"Orchestration in {path}" + (f" ({len(svc_names)} services)" if svc_names else ""),
            })
        elif base in ("procfile", "fly.toml"):
            deployments.append({
                "id": f"deploy:{path}",
                "name": f"Deployment Config ({base})",
                "platform": "Fly.io" if base == "fly.toml" else "Heroku / Procfile",
                "file_path": path,
                "framework": "App Process Definition",
                "entry_targets": [],
                "details": f"Process/platform configuration in {path}",
            })
    return deployments


def _scan_security_and_debt_signals(files_by_path: Dict[str, str]) -> List[Dict[str, Any]]:
    """Static read-only scan for security & technical debt indicators without recording secret values."""
    indicators: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, int, str]] = set()
    code_exts = (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".java")

    def _add(kind: str, severity: str, file_path: str, line_no: int, summary: str, guidance: str) -> None:
        key = (file_path, line_no, kind)
        if key in seen or len(indicators) >= 40:
            return
        seen.add(key)
        indicators.append({
            "type": kind,
            "severity": severity,
            "file_path": file_path,
            "line_number": line_no,
            "summary": summary,
            "recommended_action": guidance,
        })

    for path, content in files_by_path.items():
        if not content:
            continue
        norm = path.replace("\\", "/")
        low_path = norm.lower()
        if _is_test_file(norm) or not low_path.endswith(code_exts):
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", "//")):
                continue
            low_line = stripped.lower()
            if ("allow_origins" in low_line and '"*"' in low_line) or ("allow_origins" in low_line and "'*'" in low_line):
                _add(
                    "permissive_cors",
                    "medium",
                    norm,
                    lineno,
                    f"Wildcard CORS configuration (`allow_origins=['*']`) detected in `{norm}:{lineno}`.",
                    "Restrict CORS origins to explicit frontend/production domains via environment configuration.",
                )
            elif "shell=true" in low_line:
                _add(
                    "unsafe_subprocess_shell",
                    "high",
                    norm,
                    lineno,
                    f"Subprocess invoked with `shell=True` in `{norm}:{lineno}`.",
                    "Pass command arguments as an explicit list with `shell=False`.",
                )
            elif re.search(r"\b(eval|exec)\s*\(", stripped) and "re.exec" not in low_line and "execute(" not in low_line:
                _add(
                    "dynamic_code_execution",
                    "high",
                    norm,
                    lineno,
                    f"Dynamic code execution call (`eval`/`exec`) detected in `{norm}:{lineno}`.",
                    "Avoid executing dynamic strings; replace with safe parsing or explicit dispatch.",
                )
            elif re.search(r'\.execute\(\s*(f["\']|["\'][^"\']*%\s|["\'][^"\']*\+\s)', stripped):
                _add(
                    "dynamic_sql_interpolation",
                    "high",
                    norm,
                    lineno,
                    f"Potential string interpolation inside SQL `.execute(...)` in `{norm}:{lineno}`.",
                    "Use parameterized queries / bound SQL parameters.",
                )
            elif re.match(
                r'^(?:[A-Z0-9_]*SECRET[A-Z0-9_]*|[A-Z0-9_]*API_KEY[A-Z0-9_]*|[A-Z0-9_]*PASSWORD[A-Z0-9_]*)\s*=\s*["\'][^"\']{8,}["\']',
                stripped,
            ):
                var_name = stripped.split("=", 1)[0].strip()
                if "example" not in low_line and "changeme" not in low_line and "placeholder" not in low_line:
                    _add(
                        "hardcoded_credential_literal",
                        "medium",
                        norm,
                        lineno,
                        f"String literal assigned to `{var_name}` in `{norm}:{lineno}` (value redacted).",
                        f"Load `{var_name}` from server environment variables rather than committing fallback literals.",
                    )
    return indicators


def _detect_auth_and_communication(
    files_by_path: Dict[str, str],
    routes: List[Dict[str, Any]],
    manifests: Dict[str, Any],
    module_dependencies: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Identifies authentication mechanisms and inter-component communication patterns from static evidence."""
    auth_mechanisms: List[Dict[str, Any]] = []
    seen_auth: Set[str] = set()
    comm_patterns: List[Dict[str, Any]] = []
    seen_comm: Set[str] = set()

    py_pkgs = {str(d.get("name") or "").lower() for d in (manifests.get("python_dependencies") or [])}
    js_pkgs = {str(k).lower() for k in (manifests.get("js_dependencies") or {}).keys()}
    java_pkgs = {str(d.get("name") or "").lower() for d in (manifests.get("java_dependencies") or [])}

    for path, content in files_by_path.items():
        if not content:
            continue
        norm = path.replace("\\", "/")
        low = content.lower()
        if any(tok in low for tok in ("jwt", "jose", "pyjwt", "oauth2passwordbearer", "bearer ")):
            if "JWT / Bearer Token Authentication" not in seen_auth:
                seen_auth.add("JWT / Bearer Token Authentication")
                auth_mechanisms.append({
                    "mechanism": "JWT / Bearer Token Authentication",
                    "confidence": "INFERRED",
                    "file_path": norm,
                    "evidence": f"Token/JWT constructs detected in `{norm}`.",
                })
        if "@preauthorize" in low or "spring-boot-starter-security" in low or any("security" in jp for jp in java_pkgs):
            if "Spring Security / Role Annotations" not in seen_auth:
                seen_auth.add("Spring Security / Role Annotations")
                auth_mechanisms.append({
                    "mechanism": "Spring Security / Role Annotations",
                    "confidence": "INFERRED",
                    "file_path": norm,
                    "evidence": f"Spring Security directives found in `{norm}`.",
                })
        if any(tok in low for tok in ("sessionmiddleware", "express-session", "nextauth", "cookies.get")):
            if "Session / Cookie Authentication" not in seen_auth:
                seen_auth.add("Session / Cookie Authentication")
                auth_mechanisms.append({
                    "mechanism": "Session / Cookie Authentication",
                    "confidence": "INFERRED",
                    "file_path": norm,
                    "evidence": f"Session or cookie auth middleware referenced in `{norm}`.",
                })
        if any(tok in low for tok in ("websocket", "socket.io", "@app.websocket")):
            if "WebSocket Real-Time Channel" not in seen_comm:
                seen_comm.add("WebSocket Real-Time Channel")
                comm_patterns.append({
                    "pattern": "WebSocket Real-Time Channel",
                    "file_path": norm,
                    "evidence": f"WebSocket usage detected in `{norm}`.",
                })
        if "celery" in py_pkgs or "backgroundtasks" in low or "asyncthread" in low or "rq" in py_pkgs:
            if "Background Task Processing" not in seen_comm:
                seen_comm.add("Background Task Processing")
                comm_patterns.append({
                    "pattern": "Background Task Processing",
                    "file_path": norm,
                    "evidence": f"Async/background worker pattern detected in `{norm}`.",
                })

    if routes:
        comm_patterns.append({
            "pattern": "HTTP / REST API Endpoints",
            "file_path": routes[0].get("file_path") or "",
            "evidence": f"{len(routes)} HTTP endpoint definitions extracted across backend modules.",
        })
    if module_dependencies:
        comm_patterns.append({
            "pattern": "Internal Module Imports",
            "file_path": module_dependencies[0].get("source_file") or "",
            "evidence": f"{len(module_dependencies)} internal source-to-source import relationships traced.",
        })
    if js_pkgs & {"axios", "swr", "@tanstack/react-query"} or any(
        "fetch(" in (c or "") for p, c in files_by_path.items() if p.lower().endswith((".ts", ".tsx", ".js", ".jsx"))
    ):
        comm_patterns.append({
            "pattern": "Frontend-to-Backend HTTP Client",
            "file_path": next(
                (p for p in files_by_path if p.lower().endswith((".ts", ".tsx", ".js", ".jsx"))),
                "package.json",
            ),
            "evidence": "Browser client uses HTTP fetch/axios/React Query calls to communicate with backend services.",
        })

    return {
        "auth_mechanisms": auth_mechanisms,
        "communication_patterns": comm_patterns,
    }


def reconstruct_architectural_decisions(
    files_by_path: Dict[str, str],
    analysis: Dict[str, Any],
    tree_paths: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Reconstructs architectural decisions strictly grounded in repository documentation (CONFIRMED)
    and observed implementation evidence (INFERRED). Never fabricates motivations or DB/API nodes.
    """
    decisions: List[Dict[str, Any]] = []
    seen_titles: Set[str] = set()
    tree_paths = tree_paths or list(files_by_path.keys())

    def _push(
        title: str,
        description: str,
        reasoning: str,
        confidence_status: str,
        category: str,
        source_reference: str,
        evidence_files: List[str],
        evidence_snippet: str,
    ) -> None:
        key = title.strip().lower()[:90]
        if key in seen_titles:
            return
        seen_titles.add(key)
        decisions.append({
            "title": title[:220],
            "description": description[:1200],
            "reasoning": reasoning[:1200],
            "confidence_status": confidence_status,
            "category": category,
            "source_reference": source_reference[:240],
            "evidence_files": list(dict.fromkeys([f for f in evidence_files if f]))[:8],
            "evidence_snippet": evidence_snippet[:500],
        })

    # 1. Explicit documentation / ADR extraction -> CONFIRMED
    doc_candidates = sorted(
        p for p in files_by_path.keys()
        if p.lower().endswith(".md") and (
            p.lower().endswith(("readme.md", "architecture.md", "design.md", "decisions.md"))
            or "/adr" in p.lower()
            or "architecture" in p.lower()
            or "decision" in p.lower()
        )
    )
    for doc_path in doc_candidates:
        content = files_by_path.get(doc_path) or ""
        lines = content.splitlines()
        for idx, raw_ln in enumerate(lines):
            ln = raw_ln.strip()
            if re.match(r"^#{1,3}\s+(future|proposed|roadmap|planned|architecture|tech\s*stack|design|decision|models|pipeline|overview|deployment|database|api)", ln, re.I):
                heading = re.sub(r"^#+\s*", "", ln).strip()
                snippet_lines = [
                    x.strip() for x in lines[idx + 1: idx + 8]
                    if x.strip() and not x.strip().startswith("#")
                ]
                snippet = " ".join(snippet_lines)[:420]
                title_low = heading.lower()
                is_proposed = any(k in title_low for k in ("future", "proposed", "roadmap", "phase 2", "planned", "backlog"))
                if len(snippet) >= 24:
                    _push(
                        title=f"{'Proposed / Future ' if is_proposed else 'Documented '}{heading} ({doc_path})",
                        description=snippet,
                        reasoning=(
                            f"Explicitly described as future/proposed work in `{doc_path}` under `## {heading}` (not confirmed current implementation)."
                            if is_proposed
                            else f"Confirmed directly from repository documentation `{doc_path}` under section `## {heading}`."
                        ),
                        confidence_status="INFERRED" if is_proposed else "CONFIRMED",
                        category="proposed_architecture" if is_proposed else "documentation",
                        source_reference=doc_path,
                        evidence_files=[doc_path],
                        evidence_snippet=snippet,
                    )

    # 2. Implementation-inferred architectural decisions -> INFERRED
    py_deps = analysis.get("python_dependencies") or []
    js_deps = analysis.get("js_dependencies") or {}
    go_deps = analysis.get("go_dependencies") or []
    java_deps = analysis.get("java_dependencies") or []
    routes = analysis.get("api_endpoints") or []
    schemas = analysis.get("schema_records") or []
    db_engines = analysis.get("db_engines") or []
    ml_models = analysis.get("ml_models") or []
    datasets = analysis.get("datasets") or []
    deployments = analysis.get("deployments") or []
    components = analysis.get("components") or []
    manifest_files = analysis.get("manifest_files") or []
    auth_mechs = analysis.get("auth_mechanisms") or []
    comm_patterns = analysis.get("communication_patterns") or []

    py_names = {str(d.get("name") or "").lower() for d in py_deps}
    js_names = {str(k).lower() for k in js_deps.keys()}
    go_names = {str(d.get("name") or "").lower() for d in go_deps}
    java_names = {str(d.get("name") or "").lower() for d in java_deps}

    backend_fw: List[str] = []
    for pkg, label in [("fastapi", "FastAPI"), ("flask", "Flask"), ("django", "Django"), ("starlette", "Starlette")]:
        if pkg in py_names:
            backend_fw.append(label)
    for pkg, label in [("express", "Express"), ("fastify", "Fastify"), ("@nestjs/core", "NestJS")]:
        if pkg in js_names:
            backend_fw.append(label)
    if any("gin-gonic/gin" in g for g in go_names):
        backend_fw.append("Go Gin")
    elif any("go-chi/chi" in g or "gorilla/mux" in g or "labstack/echo" in g for g in go_names):
        backend_fw.append("Go HTTP Router")
    if any("spring-boot" in j for j in java_names):
        backend_fw.append("Java Spring Boot")

    frontend_fw: List[str] = []
    for pkg, label in [("react", "React"), ("next", "Next.js"), ("vue", "Vue"), ("svelte", "Svelte"), ("vite", "Vite")]:
        if pkg in js_names:
            frontend_fw.append(label)

    route_files = list(dict.fromkeys([r.get("file_path") for r in routes if r.get("file_path")]))
    if backend_fw or frontend_fw or routes:
        if frontend_fw and (backend_fw or routes):
            topo_title = f"Decoupled Frontend ({', '.join(frontend_fw[:3])}) & Backend API ({', '.join(backend_fw[:3]) or 'HTTP Service'})"
            topo_desc = (
                f"Repository separates browser UI packages ({', '.join(frontend_fw)}) from server API handlers "
                f"({len(routes)} extracted endpoints across {len(route_files) or 1} backend files)."
            )
        elif backend_fw or routes:
            topo_title = f"Service-Oriented {', '.join(backend_fw[:3]) or 'Backend'} API Architecture"
            topo_desc = (
                f"Application exposes {len(routes)} HTTP endpoint(s) implemented in "
                f"{', '.join(route_files[:4]) or 'backend modules'} using {', '.join(backend_fw) or 'HTTP routing'}."
            )
        else:
            topo_title = f"Frontend Application Stack ({', '.join(frontend_fw[:3])})"
            topo_desc = f"Client-side web application configured via manifests ({', '.join(manifest_files[:3]) or 'package.json'})."
        ev_files = [*route_files[:4], *manifest_files[:3]]
        _push(
            title=topo_title,
            description=topo_desc,
            reasoning="Inferred from detected package manifests, framework imports, and AST/static route definitions.",
            confidence_status="INFERRED",
            category="architecture",
            source_reference=", ".join(ev_files[:3]) or "repository manifests",
            evidence_files=ev_files,
            evidence_snippet=topo_desc,
        )

    # Database choice OR explicit stateless finding (never fabricate DB tables!)
    schema_files = list(dict.fromkeys([s.get("file_path") for s in schemas if s.get("file_path")]))
    db_dep_hits = [
        d for d in sorted(py_names | js_names | java_names)
        if any(k in d for k in ("sqlalchemy", "alembic", "psycopg", "sqlite", "pymongo", "prisma", "typeorm", "sequelize", "mongoose", "hibernate", "jdbc"))
    ]
    if schemas or db_engines or db_dep_hits:
        engines_str = ", ".join(db_engines) if db_engines else ", ".join(db_dep_hits[:4])
        ev_files = schema_files[:4] or manifest_files[:2]
        db_desc = (
            f"Persistence uses {engines_str or 'structured schema definitions'} with {len(schemas)} detected model/table(s)"
            + (f" across {', '.join(schema_files[:3])}." if schema_files else ".")
        )
        _push(
            title=f"Persistence & Schema Layer ({engines_str or 'Database Models'})",
            description=db_desc,
            reasoning="Inferred from statically parsed ORM models/SQL DDL definitions and database driver dependencies.",
            confidence_status="INFERRED",
            category="database",
            source_reference=", ".join(ev_files[:3]) or "database configuration",
            evidence_files=ev_files,
            evidence_snippet=db_desc,
        )
    elif files_by_path:
        _push(
            title="Stateless / File-Based Persistence (No Database Layer Detected)",
            description=(
                f"Static analysis of {len(files_by_path)} repository files and manifests "
                f"({', '.join(manifest_files[:3]) or 'inspected source files'}) found zero ORM models, SQL DDL migrations, or database drivers."
            ),
            reasoning="Inferred from absence of database libraries and schema models in analyzed code and dependency manifests.",
            confidence_status="INFERRED",
            category="database",
            source_reference=", ".join(manifest_files[:2]) or next(iter(files_by_path.keys())),
            evidence_files=manifest_files[:3] or list(files_by_path.keys())[:3],
            evidence_snippet="Zero ORM models, SQL DDL tables, or database driver packages detected in analyzed repository files.",
        )

    # AI / ML pipeline integration
    ml_pkgs = [
        p for p in sorted(py_names | js_names)
        if p in ("scikit-learn", "sklearn", "torch", "transformers", "vadersentiment", "textblob", "nltk", "spacy", "xgboost", "tensorflow", "joblib", "openai", "google-genai", "langchain", "chromadb")
    ]
    ml_comp_files: List[str] = []
    for comp in components:
        if comp.get("key") in ("ml_pipeline", "nlp_engine"):
            ml_comp_files.extend(comp.get("files") or [])
    if ml_models or datasets or ml_pkgs or ml_comp_files:
        ml_parts: List[str] = []
        if ml_pkgs:
            ml_parts.append(f"ML/NLP libraries ({', '.join(ml_pkgs[:5])})")
        if ml_models:
            ml_parts.append(f"{len(ml_models)} serialized model artifact(s) ({', '.join(m.get('name', '') for m in ml_models[:3])})")
        if datasets:
            ml_parts.append(f"{len(datasets)} dataset reference(s)")
        ml_desc = f"Project integrates {', '.join(ml_parts) or 'NLP/ML processing modules'}."
        ev_files = list(dict.fromkeys([*ml_comp_files[:4], *manifest_files[:2]]))
        _push(
            title="AI / ML Training & Inference Integration",
            description=ml_desc,
            reasoning="Inferred from ML/NLP package imports, model artifact references, and training/inference modules.",
            confidence_status="INFERRED",
            category="ai_ml",
            source_reference=", ".join(ev_files[:3]) or "ML modules",
            evidence_files=ev_files,
            evidence_snippet=ml_desc,
        )

    # Auth structure
    if auth_mechs:
        auth_labels = ", ".join(a["mechanism"] for a in auth_mechs[:3])
        auth_files = [a["file_path"] for a in auth_mechs if a.get("file_path")]
        auth_desc = f"Access control relies on {auth_labels}."
        _push(
            title=f"Authentication Architecture ({auth_labels})",
            description=auth_desc,
            reasoning="Inferred from security middleware, token verification helpers, and protected route definitions.",
            confidence_status="INFERRED",
            category="security_auth",
            source_reference=", ".join(auth_files[:3]) or "auth modules",
            evidence_files=auth_files,
            evidence_snippet="; ".join(a["evidence"] for a in auth_mechs[:2]),
        )

    # Deployment architecture
    if deployments:
        dep_platforms = ", ".join(dict.fromkeys([d.get("platform", "") for d in deployments if d.get("platform")]))
        dep_files = [d.get("file_path", "") for d in deployments if d.get("file_path")]
        dep_desc = (
            f"Deployment and automation configured for {dep_platforms} via "
            f"{', '.join(dep_files[:4])}."
        )
        _push(
            title=f"Deployment & CI/CD Topology ({dep_platforms})",
            description=dep_desc,
            reasoning="Inferred from cloud deployment descriptors, container specs, and workflow definitions.",
            confidence_status="INFERRED",
            category="deployment",
            source_reference=", ".join(dep_files[:3]),
            evidence_files=dep_files,
            evidence_snippet="; ".join(d.get("details", "") for d in deployments[:3]),
        )

    # Component communication / modularity
    mod_deps = analysis.get("module_dependencies") or []
    if mod_deps or len(comm_patterns) >= 2:
        comm_labels = ", ".join(c["pattern"] for c in comm_patterns[:4])
        ev_files = [c.get("file_path", "") for c in comm_patterns if c.get("file_path")]
        comm_desc = f"Inter-module communication uses {comm_labels} with {len(mod_deps)} internal import link(s)."
        _push(
            title="Component Communication & Modularity",
            description=comm_desc,
            reasoning="Inferred from internal import graph edges, router includes, and API client invocations.",
            confidence_status="INFERRED",
            category="communication",
            source_reference=", ".join(ev_files[:3]) or "source modules",
            evidence_files=ev_files,
            evidence_snippet=comm_desc,
        )

    if not decisions:
        _push(
            title="Architectural Rationale Unknown",
            description=(
                f"Analyzed {len(tree_paths)} repository paths, but found insufficient architectural documentation, "
                "dependency manifests, API route handlers, or deployment specs to reconstruct system decisions."
            ),
            reasoning="Neither explicit ADRs/README design sections nor identifiable runtime/stack manifests were found.",
            confidence_status="UNKNOWN",
            category="architecture",
            source_reference=", ".join(tree_paths[:3]) or "repository root",
            evidence_files=tree_paths[:3],
            evidence_snippet="No architectural decision documentation or runtime stack manifests detected.",
        )

    return decisions


def _augment_extended_language_and_intelligence(
    files_by_path: Dict[str, str],
    tree_paths: List[str],
    routes: List[Dict[str, Any]],
    schemas: List[Dict[str, Any]],
    functions: List[Dict[str, Any]],
    classes: List[Dict[str, Any]],
    todos: List[Dict[str, Any]],
    db_engines: Set[str],
    all_test_files: List[str],
    file_test_coverage: Dict[str, str],
    file_imports_map: Dict[str, List[str]],
    analyzed_languages: Set[str],
    unsupported_files_count: int,
    manifests: Dict[str, Any],
    deployments: List[Dict[str, Any]],
    ml_models: List[Dict[str, Any]],
    datasets: List[Dict[str, Any]],
    module_dependencies: List[Dict[str, Any]],
    comp_map: Dict[str, Dict[str, Any]],
    file_summaries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Processes Go/Java files, updates component summaries, security/auth patterns, and architectural decisions."""
    extra_tests = 0
    extra_env_vars: List[str] = []
    handled_extra_files = 0
    summary_by_path = {fs["file_path"]: fs for fs in file_summaries}

    for path, content in files_by_path.items():
        if not content:
            continue
        norm = path.replace("\\", "/")
        low = norm.lower()
        sig: Optional[Dict[str, Any]] = None
        if low.endswith(".go"):
            analyzed_languages.add("Go")
            handled_extra_files += 1
            sig = _extract_go_signals(norm, content)
        elif low.endswith(".java"):
            analyzed_languages.add("Java")
            handled_extra_files += 1
            sig = _extract_java_signals(norm, content)
        elif low.endswith((".yml", ".yaml", ".toml", ".xml", ".gradle", ".kts", ".md", ".json")):
            handled_extra_files += 1

        if sig:
            new_funcs = sig.get("functions") or []
            new_routes = sig.get("routes") or []
            new_classes = sig.get("classes") or []
            new_models = sig.get("models") or []
            functions.extend(new_funcs)
            routes.extend(new_routes)
            classes.extend(new_classes)
            schemas.extend(new_models)
            todos.extend(sig.get("todos") or [])
            db_engines.update(sig.get("db_engines") or [])
            extra_tests += sig.get("test_count", 0)
            file_imports_map[norm] = sig.get("imports") or []
            for ev in sig.get("env_vars") or []:
                if ev not in extra_env_vars:
                    extra_env_vars.append(ev)

            if (_is_test_file(norm) or norm.lower().endswith("_test.go") or sig.get("test_count", 0) > 0) and norm not in all_test_files:
                all_test_files.append(norm)

            comp_key, comp_label, comp_desc = _classify_file_component(
                norm, new_funcs, new_routes, new_models, sig.get("imports") or []
            )
            comp = comp_map.setdefault(comp_key, {
                "key": comp_key,
                "name": comp_label,
                "description": comp_desc,
                "files": [],
                "route_count": 0,
                "function_count": 0,
            })
            if norm not in comp["files"]:
                comp["files"].append(norm)
            comp["route_count"] += len(new_routes)
            comp["function_count"] += len(new_funcs)

            if norm in summary_by_path:
                summary_by_path[norm]["component_key"] = comp_key
                summary_by_path[norm]["component_name"] = comp_label
                summary_by_path[norm]["functions_count"] = len(new_funcs)
                summary_by_path[norm]["routes_count"] = len(new_routes)
                summary_by_path[norm]["models_count"] = len(new_models)

    if handled_extra_files and unsupported_files_count >= handled_extra_files:
        unsupported_files_count -= handled_extra_files
    elif handled_extra_files:
        unsupported_files_count = max(0, unsupported_files_count - handled_extra_files)

    security_indicators = _scan_security_and_debt_signals(files_by_path)
    comm_auth = _detect_auth_and_communication(files_by_path, routes, manifests, module_dependencies)
    return {
        "extra_tests": extra_tests,
        "extra_env_vars": extra_env_vars,
        "unsupported_files_count": unsupported_files_count,
        "security_indicators": security_indicators,
        "auth_mechanisms": comm_auth["auth_mechanisms"],
        "communication_patterns": comm_auth["communication_patterns"],
    }


def _classify_file_component(path: str, file_funcs: List[Dict[str, Any]], file_routes: List[Dict[str, Any]], file_models: List[Dict[str, Any]], file_imports: List[str]) -> Tuple[str, str, str]:
    """Classifies a source/config file using actual AST imports, routes, and models rather than filenames alone."""
    low = path.replace("\\", "/").lower()
    base = low.rsplit("/", 1)[-1]
    imp_joined = " ".join(file_imports).lower()

    web_api_indicators = (
        "fastapi", "flask", "django", "starlette", "aiohttp", "tornado", "falcon", "sanic",
        "express", "fastify", "@nestjs", "gin-gonic", "labstack/echo", "go-chi/chi",
        "gorilla/mux", "spring-boot-starter-web", "org.springframework.web",
    )
    db_driver_indicators = (
        "sqlalchemy", "sqlmodel", "sqlite3", "psycopg2", "psycopg", "asyncpg", "pymongo",
        "motor", "prisma", "typeorm", "sequelize", "mongoose", "gorm.io", "database/sql",
        "javax.persistence", "jakarta.persistence", "jdbc",
    )
    has_web_api = bool(file_routes) or any(tok in imp_joined for tok in web_api_indicators)
    has_db_driver = any(tok in imp_joined for tok in db_driver_indicators)
    has_streamlit = "streamlit" in imp_joined

    if _is_test_file(path):
        return ("testing", "Automated Test Suite", "Unit & integration test suites validating application behavior.")
    if base in ("vercel.json", "render.yaml", "railway.json", "docker-compose.yml", "docker-compose.yaml", "procfile", "fly.toml") or base.startswith("dockerfile") or ".github/workflows/" in low:
        return ("deployment", "Deployment Infrastructure", "Cloud hosting configuration, containers, and CI/CD pipelines.")
    if low == "api/index.py" and (has_web_api or not has_streamlit):
        return ("deployment", "Deployment Infrastructure", "Serverless entrypoint adapter for cloud hosting.")
    if any(k in low for k in ("auth", "security", "jwt", "session", "permission", "rbac")):
        return ("auth", "Authentication & Security", "Identity, session management, JWT validation, and access control.")
    if has_streamlit and not has_web_api:
        return ("frontend", "Streamlit Prototype UI", "Interactive Streamlit prototype interface and visualization application (not a REST API).")
    if any(k in low for k in ("nlp", "sentiment", "tokenizer")) or any(k in imp_joined for k in ("vadersentiment", "textblob", "nltk", "spacy")):
        return ("nlp_engine", "NLP Engine", "Natural language processing, sentiment scoring, and text tokenization pipeline.")
    if any(k in low for k in ("ml_trainer", "train_", "training", "inference", "predict")) or any(k in imp_joined for k in ("sklearn", "scikit-learn", "torch", "transformers", "xgboost")):
        is_training_only = ("train" in low and "predict" not in low and "inference" not in low and not file_routes)
        desc = (
            "Model training/experimentation script (verify whether active in runtime serving)."
            if is_training_only
            else "Machine learning pipeline, feature processing, and model evaluation."
        )
        return ("ml_pipeline", "ML Training & Modeling" if is_training_only else "ML Pipeline", desc)
    if any(k in low for k in ("parser", "exporter", "pdf", "docx", "chunker", "document_processor")):
        return ("doc_processing", "Document Processing & Export", "Document extraction, batch parsing, and report export services.")
    if has_web_api or (("/routes/" in low or "/routers/" in low) and not has_streamlit):
        return ("backend_api", "Backend REST API", "HTTP API endpoints, request validation, middleware, and server handlers.")
    if file_models or low.endswith(".sql") or "alembic" in low or has_db_driver or "/migrations/" in low:
        return ("database", "Database & Persistence", "Database schema definitions, ORM models, migrations, and storage queries.")
    if ("schema" in low or "contract" in low) and any(k in imp_joined for k in ("pydantic", "dataclasses", "typing", "pandas", "numpy")):
        return ("data_contracts", "Data & Feature Schemas", "Typed data validation, feature schemas, and structured contracts (not database storage).")
    if low.endswith((".tsx", ".jsx", ".css")) or low.startswith("frontend/"):
        return ("frontend", "Frontend Application", "Client user interface components, state management, and pages.")
    return ("core_services", "Core Application Modules", "Shared utilities, orchestration, and domain services.")


def analyze_repository_files(
    files_by_path: Dict[str, str],
    tree_paths: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Hybrid deterministic repository static analyzer (Python AST + JS/TS parser + SQL DDL).
    Safely parses source code without executing any imported repository code.
    """
    tree_paths = tree_paths or list(files_by_path.keys())
    tree_paths_set = {p.replace("\\", "/") for p in tree_paths} | {p.replace("\\", "/") for p in files_by_path.keys()}
    stem_map: Dict[str, List[str]] = {}
    for tp in sorted(tree_paths_set):
        norm = tp.replace("\\", "/")
        if norm.endswith(".py"):
            stem = norm.rsplit("/", 1)[-1][:-3].lower()
            stem_map.setdefault(stem, []).append(norm)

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
    module_dependencies: List[Dict[str, Any]] = []
    seen_mod_deps: Set[Tuple[str, str]] = set()
    db_engines: Set[str] = set()
    ml_refs_by_file: Dict[str, List[str]] = {}
    dataset_refs_by_file: Dict[str, List[str]] = {}
    file_imports_map: Dict[str, List[str]] = {}

    tested_module_stems: Set[str] = set()
    tested_symbols: Set[str] = set()
    tested_paths: Set[str] = set()
    total_tests = 0
    analyzed_languages: Set[str] = set()
    unsupported_files_count = 0

    # Deduplicate identical source files by SHA-256 content hash while preserving canonical provenance
    deduped_files: Dict[str, str] = {}
    seen_hashes: Dict[str, str] = {}
    duplicate_files: List[Dict[str, str]] = []
    for path in sorted(files_by_path.keys(), key=lambda p: (len(p), p)):
        content = files_by_path[path]
        if not content:
            continue
        digest = hashlib.sha256(content.encode("utf-8", errors="ignore")).hexdigest()
        if digest in seen_hashes:
            duplicate_files.append({
                "duplicate_path": path.replace("\\", "/"),
                "canonical_path": seen_hashes[digest],
                "content_sha256": digest[:16],
            })
            continue
        seen_hashes[digest] = path.replace("\\", "/")
        deduped_files[path] = content

    for path, content in deduped_files.items():
        if not content:
            continue
        norm_path = path.replace("\\", "/")
        low = norm_path.lower()
        is_test = _is_test_file(norm_path)

        if low.endswith(SUPPORTED_PYTHON_EXTS):
            analyzed_languages.add("Python")
            res = _extract_python_ast(norm_path, content)
            functions.extend(res["functions"])
            classes.extend(res["classes"])
            routes.extend(res["routes"])
            schemas.extend(res["models"])
            todos.extend(res["todos"])
            bare_excepts.extend(res["bare_excepts"])
            incomplete_stubs.extend(res["incomplete_stubs"])
            included_routers.extend(res["included_routers"])
            db_engines.update(res.get("db_engines") or [])
            if res.get("ml_artifacts_referenced"):
                ml_refs_by_file[norm_path] = res["ml_artifacts_referenced"]
            if res.get("datasets_referenced"):
                dataset_refs_by_file[norm_path] = res["datasets_referenced"]
            file_imports_map[norm_path] = res["imports"]
            if res["migration_info"]:
                migrations.append(res["migration_info"])
            for ev in res["env_vars"]:
                if ev not in env_vars:
                    env_vars.append(ev)
            for imp_det in res.get("import_details") or []:
                target_file = _resolve_internal_python_import(
                    norm_path,
                    imp_det.get("module") or "",
                    int(imp_det.get("level") or 0),
                    tree_paths_set,
                    stem_map,
                )
                if target_file and target_file != norm_path:
                    key = (norm_path, target_file)
                    if key not in seen_mod_deps:
                        seen_mod_deps.add(key)
                        module_dependencies.append({
                            "source_file": norm_path,
                            "target_file": target_file,
                            "symbols": (imp_det.get("names") or [])[:10],
                            "evidence": f"AST import in {norm_path} -> {target_file}",
                        })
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
            res = _extract_js_ts_signals(norm_path, content)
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
            schemas.extend(_extract_sql_schemas(norm_path, content))
        else:
            if "." in norm_path.rsplit("/", 1)[-1]:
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
    for path in deduped_files.keys():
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

    manifests = _parse_dependencies_from_manifests(deduped_files)
    py_dep_names = {d["name"].lower() for d in manifests["python_dependencies"]} | {i.split(".")[0].lower() for i in all_imports}
    js_dep_names = {k.lower() for k in manifests["js_dependencies"].keys()}

    # ML Models & Datasets detection
    ml_models: List[Dict[str, Any]] = []
    seen_models: Set[str] = set()
    for p in tree_paths:
        low_p = p.lower()
        if low_p.endswith((".pkl", ".joblib", ".pt", ".pth", ".onnx", ".h5", ".safetensors")):
            base_p = p.rsplit("/", 1)[-1]
            if base_p.lower() in seen_models:
                continue
            seen_models.add(base_p.lower())
            used_by = [fp for fp, refs in ml_refs_by_file.items() if any(base_p.lower() in r.lower() for r in refs)]
            ml_models.append({
                "name": base_p,
                "file_path": p,
                "format": base_p.rsplit(".", 1)[-1].lower(),
                "referenced_by": used_by,
                "evidence": f"Model artifact in {p}" + (f"; referenced by {', '.join(used_by)}" if used_by else ""),
            })
    for fp, refs in ml_refs_by_file.items():
        for ref in refs:
            base_r = ref.replace("\\", "/").rsplit("/", 1)[-1]
            if base_r.lower() not in seen_models:
                seen_models.add(base_r.lower())
                ml_models.append({
                    "name": base_r,
                    "file_path": ref,
                    "format": base_r.rsplit(".", 1)[-1].lower() if "." in base_r else "artifact",
                    "referenced_by": [fp],
                    "evidence": f"Referenced via AST in {fp}",
                })

    datasets: List[Dict[str, Any]] = []
    seen_datasets: Set[str] = set()
    for p in tree_paths:
        low_p = p.lower()
        if low_p.endswith((".csv", ".parquet", ".jsonl")):
            base_p = p.rsplit("/", 1)[-1]
            if base_p.lower() in seen_datasets:
                continue
            seen_datasets.add(base_p.lower())
            used_by = [fp for fp, refs in dataset_refs_by_file.items() if any(base_p.lower() in r.lower() for r in refs)]
            datasets.append({
                "name": base_p,
                "file_path": p,
                "referenced_by": used_by,
                "evidence": f"Dataset file in {p}" + (f"; referenced by {', '.join(used_by)}" if used_by else ""),
            })

    deployments = _extract_deployment_configs(deduped_files, tree_paths)

    # Dynamic Architectural Components (only created for detected modules/assets)
    comp_map: Dict[str, Dict[str, Any]] = {}
    funcs_by_file: Dict[str, List[Dict[str, Any]]] = {}
    for fn in functions:
        funcs_by_file.setdefault(fn["file_path"], []).append(fn)
    routes_by_file: Dict[str, List[Dict[str, Any]]] = {}
    for rt in routes:
        routes_by_file.setdefault(rt["file_path"], []).append(rt)
    models_by_file: Dict[str, List[Dict[str, Any]]] = {}
    for sc in schemas:
        if sc.get("file_path"):
            models_by_file.setdefault(sc["file_path"], []).append(sc)

    file_summaries: List[Dict[str, Any]] = []
    for path in sorted(deduped_files.keys()):
        norm_p = path.replace("\\", "/")
        low_p = norm_p.lower()
        if not (low_p.endswith(SUPPORTED_PYTHON_EXTS + SUPPORTED_JS_TS_EXTS + SUPPORTED_SQL_EXTS) or any(d["file_path"] == norm_p for d in deployments)):
            continue
        f_funcs = funcs_by_file.get(norm_p, [])
        f_routes = routes_by_file.get(norm_p, [])
        f_models = models_by_file.get(norm_p, [])
        f_imps = file_imports_map.get(norm_p, [])
        comp_key, comp_label, comp_desc = _classify_file_component(norm_p, f_funcs, f_routes, f_models, f_imps)
        comp = comp_map.setdefault(comp_key, {
            "key": comp_key,
            "name": comp_label,
            "description": comp_desc,
            "files": [],
            "route_count": 0,
            "function_count": 0,
        })
        if norm_p not in comp["files"]:
            comp["files"].append(norm_p)
        comp["route_count"] += len(f_routes)
        comp["function_count"] += len(f_funcs)
        file_summaries.append({
            "file_path": norm_p,
            "component_key": comp_key,
            "component_name": comp_label,
            "lines": len((deduped_files[path] or "").splitlines()),
            "functions_count": len(f_funcs),
            "routes_count": len(f_routes),
            "models_count": len(f_models),
            "test_coverage": file_test_coverage.get(path, "UNVERIFIED"),
        })

    if ml_models or datasets:
        ml_comp = comp_map.setdefault("ml_pipeline", {
            "key": "ml_pipeline",
            "name": "ML Pipeline",
            "description": "Machine learning model training, serialization, and evaluation datasets.",
            "files": [],
            "route_count": 0,
            "function_count": 0,
        })
        ml_comp["ml_models"] = [m["name"] for m in ml_models]
        ml_comp["datasets"] = [d["name"] for d in datasets]

    if schemas:
        comp_map.setdefault("database", {
            "key": "database",
            "name": "Database & Persistence",
            "description": f"Database schema definitions and storage tables ({len(schemas)} detected).",
            "files": list(dict.fromkeys([s.get("file_path") for s in schemas if s.get("file_path")])),
            "route_count": 0,
            "function_count": 0,
        })

    ext_intel = _augment_extended_language_and_intelligence(
        files_by_path=deduped_files,
        tree_paths=tree_paths,
        routes=routes,
        schemas=schemas,
        functions=functions,
        classes=classes,
        todos=todos,
        db_engines=db_engines,
        all_test_files=all_test_files,
        file_test_coverage=file_test_coverage,
        file_imports_map=file_imports_map,
        analyzed_languages=analyzed_languages,
        unsupported_files_count=unsupported_files_count,
        manifests=manifests,
        deployments=deployments,
        ml_models=ml_models,
        datasets=datasets,
        module_dependencies=module_dependencies,
        comp_map=comp_map,
        file_summaries=file_summaries,
    )
    total_tests += ext_intel["extra_tests"]
    for ev in ext_intel["extra_env_vars"]:
        if ev not in env_vars:
            env_vars.append(ev)
    unsupported_files_count = ext_intel["unsupported_files_count"]

    go_dep_names = {d["name"].lower() for d in manifests.get("go_dependencies") or []}
    java_dep_names = {d["name"].lower() for d in manifests.get("java_dependencies") or []}

    architecture_layers: List[str] = []
    if (
        routes
        or any(d in py_dep_names for d in ("fastapi", "flask", "django", "starlette"))
        or any(d in js_dep_names for d in ("express", "fastify"))
        or any("gin" in d or "echo" in d or "chi" in d for d in go_dep_names)
        or any("spring-boot-starter-web" in d for d in java_dep_names)
    ):
        architecture_layers.append("Backend REST API Layer")
    if (
        schemas
        or any(d in py_dep_names for d in ("sqlalchemy", "alembic", "psycopg2", "pymongo", "prisma"))
        or any("gorm" in d for d in go_dep_names)
        or any("hibernate" in d or "jpa" in d for d in java_dep_names)
        or db_engines
    ):
        architecture_layers.append("Database & Persistence Layer")
    if any(d in js_dep_names for d in ("react", "vue", "svelte", "vite", "next")):
        architecture_layers.append("Frontend SPA / UI Layer")
    if ml_models or any(d in py_dep_names for d in ("sklearn", "scikit-learn", "torch", "transformers", "nltk", "spacy", "xgboost", "tensorflow", "joblib", "vadersentiment", "textblob")):
        architecture_layers.append("ML / NLP Training & Inference Pipeline")
    if deployments:
        architecture_layers.append("Containerization & Cloud Deployment")
    if all_test_files or total_tests > 0:
        architecture_layers.append(f"Automated Test Suite ({max(total_tests, len(all_test_files))} test definitions/files)")

    result_payload: Dict[str, Any] = {
        "analyzed_files_count": len(deduped_files),
        "duplicate_files_skipped": len(duplicate_files),
        "duplicate_files": duplicate_files[:25],
        "analyzed_languages": sorted(analyzed_languages),
        "unsupported_files_count": unsupported_files_count,
        "api_endpoints": routes,
        "schema_records": schemas,
        "db_engines": sorted(db_engines),
        "functions": functions[:150],
        "classes": classes[:80],
        "todos": todos[:60],
        "bare_excepts": bare_excepts[:40],
        "incomplete_stubs": incomplete_stubs[:40],
        "env_vars": env_vars,
        "env_example_keys": manifests["env_example_keys"],
        "python_dependencies": manifests["python_dependencies"],
        "js_dependencies": manifests["js_dependencies"],
        "go_dependencies": manifests.get("go_dependencies", []),
        "java_dependencies": manifests.get("java_dependencies", []),
        "manifest_files": manifests.get("manifest_files", []),
        "migrations": migrations,
        "test_files": all_test_files[:50],
        "total_test_definitions": total_tests,
        "file_test_coverage": file_test_coverage,
        "architecture_layers": architecture_layers,
        "components": list(comp_map.values()),
        "module_dependencies": module_dependencies[:100],
        "ml_models": ml_models,
        "datasets": datasets,
        "deployments": deployments,
        "file_summaries": file_summaries[:100],
        "security_indicators": ext_intel["security_indicators"],
        "auth_mechanisms": ext_intel["auth_mechanisms"],
        "communication_patterns": ext_intel["communication_patterns"],
    }
    result_payload["architectural_decisions"] = reconstruct_architectural_decisions(
        files_by_path=deduped_files,
        analysis=result_payload,
        tree_paths=tree_paths,
    )
    return result_payload
