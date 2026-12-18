"""
"Connect an existing system" kit builder (admin only).

Any organisation, any platform: the admin fills in a short form in the dashboard, and AuraScan returns a zip with the
drop-in kit for their platform (or for ALL platforms when they are not sure) with every setting already filled in:
AuraScan address, a new public + secret key, their database, users table, match column and session mapping.
Nothing in the organisation's system changes. The kits only READ their users table.
"""
import base64
import io
import json
import re
import zipfile
from datetime import datetime
from typing import Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import integration as I
from app import main as core

router = APIRouter(prefix="/api/v1/dropin", tags=["Connect an existing system"])
KITS = core.BASE / "integrations"

PLATFORMS = {
    "php": "PHP", "node": "Node.js (Express)", "flask": "Python - Flask", "fastapi": "Python - FastAPI",
    "dotnet": ".NET (ASP.NET Core)", "java": "Java (Spring Boot / Tomcat)", "laravel": "Laravel",
    "wordpress": "WordPress", "django": "Django", "other": "Other language (Ruby, Go, ...)",
}
DBS = {"mysql": "MySQL / MariaDB", "postgres": "PostgreSQL", "sqlserver": "SQL Server", "sqlite": "SQLite"}
DEFAULT_PORT = {"mysql": "3306", "postgres": "5432", "sqlserver": "1433", "sqlite": ""}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,63}$")
SKEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]{0,63}$")


class PkgIn(BaseModel):
    name: str
    platform: str = "all"
    faceid_url: str
    db_type: str = "mysql"
    db_host: str = "localhost"
    db_port: str = ""
    db_name: str = ""
    db_user: str = ""
    db_pass: str = ""
    users_table: str = "users"
    match_column: str = "id"
    session: Dict[str, str] = {"user_id": "id"}
    after_login: str = "/"
    current_user_key: Optional[str] = None
    current_user_column: str = "id"
    name_column: str = "name"
    email_column: str = "email"


# ------------------------------------------------------------------ literal helpers (values go into code safely)
def js(v):    # JSON string literal: valid in JS, Python, C#, Java
    return json.dumps(str(v))


def php(v):
    return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"


def cs(v):    # C# / Java: JSON escaping is compatible, but "\/" is not produced by json.dumps, fine
    return json.dumps(str(v))


def _check(b: PkgIn):
    if not b.name.strip():
        raise HTTPException(400, "Give the system a name")
    if b.platform not in PLATFORMS and b.platform != "all":
        raise HTTPException(400, "Unknown platform")
    if b.db_type not in DBS:
        raise HTTPException(400, "Unknown database type")
    if not re.match(r"^https?://[^\s\"'<>]+$", b.faceid_url.strip()):
        raise HTTPException(400, "AuraScan address must start with http:// or https://")
    for label, v in [("Users table", b.users_table), ("Match column", b.match_column), ("Current user column", b.current_user_column)] + \
            [("Name column", b.name_column)] * bool(b.name_column) + [("Email column", b.email_column)] * bool(b.email_column):
        if not IDENT.match(v or ""):
            raise HTTPException(400, f"{label} '{v}' is not a valid table/column name (letters, numbers, _ and . only)")
    if not b.session:
        raise HTTPException(400, "Add at least one session value (what the password login stores)")
    for k, col in b.session.items():
        if not SKEY.match(k) or not IDENT.match(col):
            raise HTTPException(400, f"Session line '{k} = {col}' is not valid")
    if b.current_user_key and not SKEY.match(b.current_user_key):
        raise HTTPException(400, "Current user session key is not valid")
    if not b.after_login.startswith("/") or any(c in b.after_login for c in "\"'<> \\"):
        raise HTTPException(400, "After-login page must be a path on their site, e.g. /dashboard")
    for v in (b.db_host, b.db_port, b.db_name, b.db_user):
        if any(c in v for c in "\r\n"):
            raise HTTPException(400, "Database settings must be on one line")


def _cu(b: PkgIn):
    """Session key + column that identify the signed-in user (for the optional profile button)."""
    if b.current_user_key:
        return b.current_user_key, b.current_user_column
    for k, col in b.session.items():
        if col == b.current_user_column:
            return k, col
    k, col = next(iter(b.session.items()))
    return k, col


# ------------------------------------------------------------------ per-platform builders
def _db(b: PkgIn):
    host = b.db_host or "localhost"
    port = b.db_port or DEFAULT_PORT[b.db_type]
    name = b.db_name or ("FILL_IN_DATABASE_NAME" if b.db_type != "sqlite" else "FILL_IN_PATH/to/database.db")
    user = b.db_user or ("FILL_IN_DB_USER" if b.db_type != "sqlite" else "")
    pw = b.db_pass if b.db_pass or b.db_user else ("FILL_IN_DB_PASSWORD" if b.db_type != "sqlite" else "")
    return host, port, name, user, pw


def build_php(b, pk, sk, url):
    host, port, name, user, pw = _db(b)
    dsn = {"mysql": f"mysql:host={host};port={port};dbname={name};charset=utf8mb4",
           "postgres": f"pgsql:host={host};port={port};dbname={name}",
           "sqlserver": f"sqlsrv:Server={host},{port};Database={name}",
           "sqlite": f"sqlite:{name}"}[b.db_type]
    k, col = _cu(b)
    sess = "\n".join(f"        {php(sk_)} => {php(c)}," for sk_, c in b.session.items())
    cfg = f"""<?php
/*
 * AuraScan drop-in kit for "{b.name.replace('*/', '')}": THE ONLY FILE YOU EDIT (already filled in by AuraScan).
 * Nothing in your existing system or database is changed. The kit only READS your users table.
 */
return [
    /* ---- 1. AuraScan server and keys ---- */
    'faceid_url' => {php(url)},
    'public_key' => {php(pk)},
    'secret_key' => {php(sk)},      // stays on the server, never shown to browsers

    /* ---- 2. Your EXISTING database (read-only) ---- */
    'db_dsn'  => {php(dsn)},
    'db_user' => {php(user)},
    'db_pass' => {php(pw)},
    'users_table' => {php(b.users_table)},
    'match_column' => {php(b.match_column)},   // the admin types this value into AuraScan's "External ID"

    /* ---- 3. Sign the person in exactly like your password login does ($_SESSION key => column) ---- */
    'session' => [
{sess}
    ],
    'session_fixed' => [],
    'session_name' => '',
    'after_login' => {php(b.after_login)},
    'on_login' => null,

    /* ---- 4. Optional "Enable face sign-in" on the profile page ---- */
    'current_user' => ['session_key' => {php(k)}, 'column' => {php(col)}],
    'name_column'  => {php(b.name_column)},
    'email_column' => {php(b.email_column)},

    'button_text' => 'Sign in with face',
    'kit_url' => '',
];
"""
    files = {f"php/faceid/{p.name}": p.read_bytes() for p in (KITS / "dropin/php/faceid").iterdir() if p.is_file() and p.name != "config.php"}
    files["php/faceid/config.php"] = cfg.encode()
    files["php/README.md"] = (KITS / "dropin/php/README.md").read_bytes()
    steps = f"""PHP
  1. Copy the folder  php/faceid  into the website's main folder (next to its login page).
     Settings are already filled in: php/faceid/config.php  (check the database password).
  2. Add ONE line to the login page, under the login form:
        <?php include __DIR__ . '/faceid/button.php'; ?>
     (plain .html login page:  <script src="/faceid/button.php"></script>)
  3. Optional, profile page:   <?php include __DIR__ . '/faceid/enable-button.php'; ?>
"""
    return files, steps


def build_node(b, pk, sk, url):
    host, port, name, user, pw = _db(b)
    k, col = _cu(b)
    if b.db_type == "mysql":
        dbcode = f"""const mysql = require("mysql2/promise");          // npm install mysql2
const pool = mysql.createPool({{ host: {js(host)}, port: {port or 3306}, user: {js(user)}, password: {js(pw)}, database: {js(name)} }});
const q = async (sql, args) => (await pool.query(sql, args))[0];
const P = (i) => "?";"""
        dep = "mysql2"
    elif b.db_type == "postgres":
        dbcode = f"""const {{ Pool }} = require("pg");                    // npm install pg
const pool = new Pool({{ host: {js(host)}, port: {port or 5432}, user: {js(user)}, password: {js(pw)}, database: {js(name)} }});
const q = async (sql, args) => (await pool.query(sql, args)).rows;
const P = (i) => "$" + (i + 1);"""
        dep = "pg"
    elif b.db_type == "sqlserver":
        dbcode = f"""const mssql = require("mssql");                     // npm install mssql
const poolP = mssql.connect({{ server: {js(host)}, port: {port or 1433}, user: {js(user)}, password: {js(pw)}, database: {js(name)},
                              options: {{ trustServerCertificate: true }} }});
const q = async (sql, args) => {{ const r = (await poolP).request(); args.forEach((a, i) => r.input("p" + i, a)); return (await r.query(sql)).recordset; }};
const P = (i) => "@p" + i;"""
        dep = "mssql"
    else:
        dbcode = f"""const Database = require("better-sqlite3");         // npm install better-sqlite3
const db = new Database({js(name)}, {{ readonly: true }});
const q = async (sql, args) => db.prepare(sql).all(...args);
const P = (i) => "?";"""
        dep = "better-sqlite3"
    sess = ", ".join(f"{js(a)}: {js(c)}" for a, c in b.session.items())
    cfg = f"""// AuraScan drop-in settings for "{b.name.replace('*/', '')}" (filled in by AuraScan). Your database is only READ.
{dbcode}
const T = {js(b.users_table)};

module.exports = {{
  faceidUrl: {js(url)},
  secretKey: process.env.FACEID_SECRET_KEY || {js(sk)},
  // Find your user by the value the admin typed into AuraScan's "External ID"
  findUser: async (ext) => (await q(`SELECT * FROM ${{T}} WHERE {b.match_column} = ${{P(0)}}`, [String(ext)]))[0],
  // Same session values as your password login (req.session key -> column)
  session: {{ {sess} }},
  afterLogin: {js(b.after_login)},
  // Optional "Enable face sign-in" on the profile page
  currentUser: async (req) => req.session && req.session[{js(k)}] != null
    ? (await q(`SELECT * FROM ${{T}} WHERE {col} = ${{P(0)}}`, [String(req.session[{js(k)}])]))[0] : null,
  matchField: {js(b.match_column)}, nameField: {js(b.name_column)}, emailField: {js(b.email_column)},
}};
"""
    files = {"node/faceid/faceid-dropin.js": (KITS / "dropin/node/faceid-dropin.js").read_bytes(),
             "node/faceid/faceid-config.js": cfg.encode()}
    steps = f"""NODE.JS (Express)
  1. Copy the folder  node/faceid  into the project.  Then:  npm install {dep}
  2. Add ONE line to the server, after the session middleware (app.use(session(...))):
        app.use(require("./faceid/faceid-dropin")(require("./faceid/faceid-config")));
  3. Login page:   {{LOGIN_LINE:/faceid/login}}
     Profile page (optional):   {{ENABLE_LINE:/faceid/enable}}
"""
    return files, steps


def _py_cfg(b, pk, sk, url):
    host, port, name, user, pw = _db(b)
    k, col = _cu(b)
    if b.db_type == "mysql":
        imp, conn, dep = "import pymysql", f"lambda: pymysql.connect(host={js(host)}, port={int(port or 3306)}, user={js(user)}, password={js(pw)}, database={js(name)})", "pymysql"
    elif b.db_type == "postgres":
        imp, conn, dep = "import psycopg2", f"lambda: psycopg2.connect(host={js(host)}, port={int(port or 5432)}, user={js(user)}, password={js(pw)}, dbname={js(name)})", "psycopg2-binary"
    elif b.db_type == "sqlserver":
        cstr = f"DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={host},{port or 1433};DATABASE={name};UID={user};PWD={pw};TrustServerCertificate=yes"
        imp, conn, dep = "import pyodbc", f"lambda: pyodbc.connect({js(cstr)})", "pyodbc"
    else:
        imp, conn, dep = "import sqlite3", f"lambda: sqlite3.connect({js(name)})", ""
    sess = ", ".join(f"{js(a)}: {js(c)}" for a, c in b.session.items())
    cfg = f'''"""AuraScan drop-in settings for {js(b.name)[1:-1]} (filled in by AuraScan). Your database is only READ."""
import os
{imp}

FACEID = {{
    "url": {js(url)},
    "secret_key": os.environ.get("FACEID_SECRET_KEY", {js(sk)}),
    "db_connect": {conn},
    "users_table": {js(b.users_table)},
    "match_column": {js(b.match_column)},      # the admin types this value into AuraScan's "External ID"
    "session": {{{sess}}},                     # same session values as your password login
    "session_fixed": {{}},
    "after_login": {js(b.after_login)},
    "current_user": {{"session_key": {js(k)}, "column": {js(col)}}},   # optional profile button
    "name_column": {js(b.name_column)}, "email_column": {js(b.email_column)},
}}
'''
    return cfg, dep


def build_flask(b, pk, sk, url, fastapi=False):
    cfg, dep = _py_cfg(b, pk, sk, url)
    folder = "fastapi" if fastapi else "flask"
    files = {f"{folder}/faceid_dropin.py": (KITS / "dropin/python/faceid_dropin.py").read_bytes(),
             f"{folder}/faceid_config.py": cfg.encode()}
    inst = f"  Then:  pip install {dep}\n" if dep else ""
    if fastapi:
        line = """        import faceid_dropin, faceid_config
        app.include_router(faceid_dropin.fastapi_router(faceid_config.FACEID))   # needs SessionMiddleware"""
        title = "PYTHON - FastAPI / Starlette"
    else:
        line = """        import faceid_dropin, faceid_config
        app.register_blueprint(faceid_dropin.flask_blueprint(faceid_config.FACEID))"""
        title = "PYTHON - Flask"
    steps = f"""{title}
  1. Copy the 2 files in  {folder}/  next to the app (app.py / main.py).
{inst}  2. Add to the app:
{line}
  3. Login page:   {{LOGIN_LINE:/faceid/login}}
     Profile page (optional):   {{ENABLE_LINE:/faceid/enable}}
"""
    return files, steps


def build_dotnet(b, pk, sk, url):
    host, port, name, user, pw = _db(b)
    conn = {"mysql": ("MySqlConnector", "MySqlConnector.MySqlConnection", f"Server={host};Port={port or 3306};Database={name};User ID={user};Password={pw}"),
            "postgres": ("Npgsql", "Npgsql.NpgsqlConnection", f"Host={host};Port={port or 5432};Database={name};Username={user};Password={pw}"),
            "sqlserver": ("Microsoft.Data.SqlClient", "Microsoft.Data.SqlClient.SqlConnection", f"Server={host},{port or 1433};Database={name};User Id={user};Password={pw};TrustServerCertificate=True"),
            "sqlite": ("Microsoft.Data.Sqlite", "Microsoft.Data.Sqlite.SqliteConnection", f"Data Source={name};Mode=ReadOnly")}[b.db_type]
    role = next((c for k_, c in b.session.items() if "role" in k_.lower()), None)
    claims = [f"[ClaimTypes.NameIdentifier] = {cs(b.current_user_column)}"]
    if b.name_column:
        claims.append(f"[ClaimTypes.Name] = {cs(b.name_column)}")
    if role:
        claims.append(f"[ClaimTypes.Role] = {cs(role)}")
    snippet = f"""// AuraScan drop-in for "{b.name.replace('*/', '')}" (filled in by AuraScan).  NuGet: dotnet add package {conn[0]}
// In Program.cs: add these usings at the top ...
using System.Security.Claims;
using FaceId.DropIn;

// ... and this block AFTER app.UseAuthentication();
app.MapFaceIdDropIn(o => {{
    o.FaceIdUrl  = {cs(url)};
    o.SecretKey  = builder.Configuration["FaceId:SecretKey"] ?? {cs(sk)};
    o.Connection = () => new {conn[1]}({cs(conn[2])});
    o.UsersTable = {cs(b.users_table)};
    o.MatchColumn = {cs(b.match_column)};      // the admin types this value into AuraScan's "External ID"
    // Copy the claims YOUR password login adds (claim type -> column):
    o.Claims = new() {{ {", ".join(claims)} }};
    o.CurrentUserColumn = {cs(b.current_user_column)};
    o.NameColumn = {cs(b.name_column)}; o.EmailColumn = {cs(b.email_column)};
    o.AfterLogin = {cs(b.after_login)};
}});
// Using ASP.NET Core Identity instead? Replace the block with:
//   app.MapFaceIdDropIn(o => {{ o.FaceIdUrl = {cs(url)}; o.SecretKey = {cs(sk)}; o.UseIdentity<ApplicationUser>(u => u.{b.match_column}); }});
"""
    files = {"dotnet/FaceIdDropIn.cs": (KITS / "dropin/dotnet/FaceIdDropIn.cs").read_bytes(),
             "dotnet/Program-add-this.cs.txt": snippet.encode()}
    steps = f""".NET (ASP.NET Core 6+)
  1. Copy  dotnet/FaceIdDropIn.cs  into the project.  Then:  dotnet add package {conn[0]}
  2. Paste the block from  dotnet/Program-add-this.cs.txt  into Program.cs, after app.UseAuthentication();
  3. Login page (_Layout / Login.cshtml):   {{LOGIN_LINE:/faceid/login}}
     Profile page (optional):   {{ENABLE_LINE:/faceid/enable}}
"""
    return files, steps


def build_java(b, pk, sk, url):
    host, port, name, user, pw = _db(b)
    jdbc, dep = {"mysql": (f"jdbc:mysql://{host}:{port or 3306}/{name}", "com.mysql:mysql-connector-j"),
                 "postgres": (f"jdbc:postgresql://{host}:{port or 5432}/{name}", "org.postgresql:postgresql"),
                 "sqlserver": (f"jdbc:sqlserver://{host}:{port or 1433};databaseName={name};encrypt=true;trustServerCertificate=true", "com.microsoft.sqlserver:mssql-jdbc"),
                 "sqlite": (f"jdbc:sqlite:{name}", "org.xerial:sqlite-jdbc")}[b.db_type]
    k, col = _cu(b)
    puts = "\n".join(f"        c.session.put({cs(a)}, {cs(cc)});" for a, cc in b.session.items())
    setup = f"""package faceid;

import java.sql.DriverManager;

/** AuraScan drop-in settings (filled in by AuraScan). Your database is only READ. */
public final class FaceIdSetup {{
    public static FaceIdDropIn.Config config() {{
        FaceIdDropIn.Config c = new FaceIdDropIn.Config();
        c.faceidUrl = {cs(url)};
        String env = System.getenv("FACEID_SECRET_KEY");
        c.secretKey = env != null ? env : {cs(sk)};
        // Spring Boot: you can use your DataSource instead:  c.connectionFactory = dataSource::getConnection;
        c.connectionFactory = () -> DriverManager.getConnection({cs(jdbc)}, {cs(user)}, {cs(pw)});
        c.usersTable = {cs(b.users_table)};
        c.matchColumn = {cs(b.match_column)};      // the admin types this value into AuraScan's "External ID"
{puts}
        c.afterLogin = {cs(b.after_login)};
        c.currentUserSessionKey = {cs(k)};       // optional profile button
        c.currentUserColumn = {cs(col)};
        c.nameColumn = {cs(b.name_column)};
        c.emailColumn = {cs(b.email_column)};
        return c;
    }}
}}
"""
    src = (KITS / "dropin/java/FaceIdDropIn.java").read_text(encoding="utf-8")
    files = {"java/faceid/FaceIdDropIn.java": ("package faceid;\n\n" + src).encode(),
             "java/faceid/FaceIdSetup.java": setup.encode()}
    steps = f"""JAVA (Spring Boot 3 / Jakarta EE / Tomcat 10+)
  1. Copy the folder  java/faceid  into src/main/java/  (package "faceid").  JDBC driver: {dep}
  2. Spring Boot: add this bean to any @Configuration class (or the main class):
        @Bean ServletRegistrationBean<faceid.FaceIdDropIn> faceid() {{
            return new ServletRegistrationBean<>(new faceid.FaceIdDropIn(faceid.FaceIdSetup.config()), "/faceid/*");
        }}
     Plain servlet app:  servletContext.addServlet("faceid", new faceid.FaceIdDropIn(faceid.FaceIdSetup.config())).addMapping("/faceid/*");
     (Spring Boot 2 / Tomcat 9: replace "jakarta.servlet" with "javax.servlet" in FaceIdDropIn.java)
  3. Login page:   {{LOGIN_LINE:/faceid/login}}
     Profile page (optional):   {{ENABLE_LINE:/faceid/enable}}
"""
    return files, steps


def _tree(folder, prefix):
    out = {}
    for p in sorted((KITS / folder).rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".class"):
            out[f"{prefix}/{p.relative_to(KITS / folder).as_posix()}"] = p.read_bytes()
    return out


def build_laravel(b, pk, sk, url):
    files = _tree("laravel", "laravel/faceid-laravel")
    setup = f"""AuraScan for Laravel: settings for "{b.name}" (filled in by AuraScan)

1) Install the package (folder laravel/faceid-laravel). See its README.md, short version:
     composer config repositories.faceid path ./faceid-laravel
     composer require faceid/laravel:@dev
     php artisan vendor:publish --tag=faceid-config
   Do NOT run the package migration: nothing in the database needs to change.

2) Add to .env:
     FACEID_URL={url}
     FACEID_PUBLIC_KEY={pk}
     FACEID_SECRET_KEY={sk}

3) In config/faceid.php, REPLACE the 'match' list with this one line (how people are linked, no database change):
     'match' => [
         ['claim' => 'external_id', 'column' => '{b.match_column}'],
     ],

4) Login view, under the login form:      <x-faceid::button mode="face" />
   Profile view (optional):               <x-faceid::enable />
"""
    files["laravel/SETUP.txt"] = setup.encode()
    steps = """LARAVEL
  Follow  laravel/SETUP.txt  (composer install of the included package, 3 lines in .env, 1 match rule,
  and  <x-faceid::button mode="face" />  on the login view). Users sign in through Laravel's own Auth.
"""
    return files, steps


def build_wordpress(b, pk, sk, url):
    files = _tree("wordpress/faceid-login", "wordpress/faceid-login")
    mc = b.match_column
    if mc.lower() in ("id", "user_id"):
        link = "leave EMPTY. External ID = the WordPress user ID (number)"
    elif mc.lower() in ("user_login", "username", "login"):
        link = "leave EMPTY. External ID = the WordPress username"
    elif mc.lower() in ("user_email", "email"):
        link = "leave EMPTY. External ID = the WordPress email"
    else:
        link = f"{mc}   (the user-meta field that holds the member number)"
    setup = f"""AuraScan for WordPress: settings for "{b.name}" (filled in by AuraScan)

1) Zip the folder  wordpress/faceid-login  and upload it: Plugins > Add New > Upload Plugin > Activate.
   (or copy the folder into wp-content/plugins/)
2) Settings > AuraScan Login, enter:
     AuraScan server URL:  {url}
     Client ID:          leave EMPTY (drop-in mode)
     Public key:         {pk}
     Secret key:         {sk}
     Link people by:     {link}
3) Done. The face button appears on wp-login.php and WooCommerce login. Users can enable it on their profile page.
"""
    files["wordpress/SETUP.txt"] = setup.encode()
    steps = """WORDPRESS / WOOCOMMERCE
  Upload the plugin in  wordpress/faceid-login  and paste the 3 values from  wordpress/SETUP.txt  into Settings > AuraScan Login.
"""
    return files, steps


def build_django(b, pk, sk, url):
    mc = b.match_column
    field = "pk" if mc.lower() == "id" else mc
    files = {"django/faceid_dropin.py": (KITS / "dropin/python/faceid_dropin.py").read_bytes()}
    setup = f"""AuraScan for Django: settings for "{b.name}" (filled in by AuraScan)
Signs people in with Django's own login(), so @login_required, permissions and the admin keep working.
Nothing in the database changes.

1) Copy  django/faceid_dropin.py  next to manage.py.
2) In the main urls.py, at the bottom:
     import os, faceid_dropin
     urlpatterns += faceid_dropin.django_urls({{
         "url": {js(url)},
         "secret_key": os.environ.get("FACEID_SECRET_KEY", {js(sk)}),
         "match_field": {js(field)},      # user field the admin types into AuraScan's "External ID"
                                          # (a related field works too, e.g. "profile__staff_no")
         "after_login": {js(b.after_login)},
     }})
3) Login template, under the login form:
     {script_line(url, pk, "login", "/faceid/login")}
   Profile template (optional):
     {script_line(url, pk, "enable", "/faceid/enable")}
"""
    files["django/SETUP.txt"] = setup.encode()
    steps = """DJANGO
  Follow  django/SETUP.txt  (copy 1 file, add 1 block to urls.py, 1 line on the login template).
  Users sign in through Django's own login().
"""
    return files, steps


def build_other(b, pk, sk, url):
    k, col = _cu(b)
    txt = f"""AuraScan drop-in for ANY language (Ruby, Go, Perl, ColdFusion, classic ASP ...): write 2 small endpoints.
Settings for "{b.name}" (filled in by AuraScan).

AuraScan URL:   {url}
Secret key:   {sk}        (server only, never put it in a web page)
Public key:   {pk}        (used by the button on the login page)

POST /faceid/login      body {{"token": "..."}}
  1. POST {url}/api/v1/token/verify
        header  X-API-Key: {sk}
        body    {{"token": "<the token>"}}
     -> {{"valid": true, "payload": {{"external_id": "...", "name": "...", "method": "face"}}}}
     Tokens work ONCE and expire after a few minutes.
  2. valid is false  -> reply 401 {{"error": "Face sign-in failed"}}
  3. SELECT * FROM {b.users_table} WHERE {b.match_column} = ?      (parameter = payload.external_id)
     no row          -> reply 403 {{"error": "Your face is recognised, but it is not linked to an account here yet."}}
  4. start a NEW session and set the same values as the password login:
{chr(10).join(f"        session[{js(a)}] = row[{js(c)}]" for a, c in b.session.items())}
     reply 200 {{"ok": true, "redirect": "{b.after_login}"}}

GET | POST | DELETE /faceid/enable      (optional profile button; signed-in users only, otherwise 401)
  ext = SELECT {b.match_column} FROM {b.users_table} WHERE {col} = session[{js(k)}]     (from YOUR database, never the browser)
  GET     -> GET {url}/api/v1/persons/lookup?identifier=<ext>   (404 = not enabled)    reply {{"enabled": true|false}}
  POST    body {{"challenge_id"}}:
             not in AuraScan -> POST {url}/api/v1/signup {{"challenge_id", "external_id": ext, "person_code": ext, "name", "email"}}
             already in    -> POST {url}/api/v1/persons/<id>/faces {{"challenge_id"}}
  DELETE  -> DELETE {url}/api/v1/persons/<id>
  All calls use header  X-API-Key: {sk}
"""
    steps = """OTHER LANGUAGE
  Write the 2 endpoints described in  other/ENDPOINTS.txt  (about 30 lines), then:
  Login page:   {LOGIN_LINE:/faceid/login}
  Profile page (optional):   {ENABLE_LINE:/faceid/enable}
"""
    return {"other/ENDPOINTS.txt": txt.encode()}, steps


BUILDERS = {"php": build_php, "node": build_node, "flask": build_flask,
            "fastapi": lambda b, pk, sk, url: build_flask(b, pk, sk, url, fastapi=True),
            "dotnet": build_dotnet, "java": build_java, "laravel": build_laravel,
            "wordpress": build_wordpress, "django": build_django, "other": build_other}


def _uname(user):
    try:
        return str(user["username"])
    except Exception:
        return "admin"


def script_line(url, pk, attr, path):
    return f'<script src="{url}/static/faceid-button.js" data-key="{pk}" data-{attr}="{path}"></script>'


@router.post("/package", summary="Build a ready-filled drop-in kit for an existing system (admin)")
def build_package(body: PkgIn, user=Depends(core.admin_only)):
    _check(body)
    url = body.faceid_url.strip().rstrip("/")
    pk = I._new_key("public")
    sk = I._new_key("secret")
    I._store_key(f"{body.name.strip()} (website)", "public", pk, "face_only")
    I._store_key(f"{body.name.strip()} (server)", "secret", sk, I.default_mode())

    chosen = list(PLATFORMS) if body.platform == "all" else [body.platform]
    files, steps = {}, []
    for p in chosen:
        f, s = BUILDERS[p](body, pk, sk, url)
        files.update(f)
        s = re.sub(r"\{LOGIN_LINE:([^}]*)\}", lambda m: script_line(url, pk, "login", m.group(1)), s)
        s = re.sub(r"\{ENABLE_LINE:([^}]*)\}", lambda m: script_line(url, pk, "enable", m.group(1)), s)
        steps.append(s)

    slug = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:40] or "system"
    head = f"""AuraScan: connect "{body.name.strip()}" WITHOUT changing it
Made {datetime.now():%Y-%m-%d %H:%M} by {_uname(user)}

Nothing in the existing system changes:
  - its database is only READ (users table: {body.users_table}), with no new tables or columns
  - its users, passwords and password login keep working exactly as before
  - you add one small file/folder plus one line on the login page

KEEP THIS ZIP SAFE: it contains the secret key ({sk[:10]}...). Never put the secret key in a web page.

AuraScan server:  {url}
  The organisation's server AND its users' browsers must be able to reach this address.
  For real use, give AuraScan an https:// address.

{"PICK THE FOLDER FOR THEIR PLATFORM. All platforms are included:" if len(chosen) > 1 else "STEPS"}
{"=" * 78}
"""
    link = f"""{"=" * 78}
LINKING PEOPLE (in AuraScan, nothing to change in their system)
  Option A, admin:  AuraScan dashboard > People > add/edit a person
                    External ID = the person's  {body.match_column}  in their system  > Enrol face (live scan)
  Option B, self-service:  the user signs in with their password, opens the profile page and presses
                    "Enable face sign-in" (needs the profile-page line above).

WHAT USERS SEE
  The login page keeps username + password and gets a "Sign in with face" button.
  Face recognised + linked  -> signed in, same as a password login, sent to {body.after_login}
  Face recognised, not linked -> "not linked to an account here yet", no access
  AuraScan unreachable          -> the password login carries on as normal
"""
    readme = head + "\n\n".join(steps) + "\n" + link
    files["START-HERE.txt"] = readme.replace("\n", "\r\n").encode()   # Windows Notepad friendly

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, data in files.items():
            z.writestr(f"faceid-kit-{slug}/{path}", data)
    return {
        "public_key": pk, "secret_key": sk,
        "login_line": script_line(url, pk, "login", "/faceid/login.php" if chosen == ["php"] else "/faceid/login"),
        "enable_line": script_line(url, pk, "enable", "/faceid/enable.php" if chosen == ["php"] else "/faceid/enable"),
        "php_line": "<?php include __DIR__ . '/faceid/button.php'; ?>" if "php" in chosen else None,
        "platforms": chosen,
        "filename": f"faceid-kit-{slug}.zip",
        "zip_base64": base64.b64encode(buf.getvalue()).decode(),
        "files": sorted(files),
    }


@router.get("/options", summary="Platforms and databases supported by the kit builder (admin)")
def options(user=Depends(core.admin_only)):
    return {"platforms": PLATFORMS, "databases": DBS}
