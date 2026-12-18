import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import jakarta.servlet.http.HttpSession;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.sql.SQLException;
import java.time.Duration;
import java.util.*;
import java.util.function.Supplier;

/**
 * AuraScan drop-in for an EXISTING Java web app (Spring Boot 3, Jakarta EE, Tomcat 10+, Jetty, WildFly ...).
 * Nothing in your app or database changes. This servlet only READS your users table.
 * (Old javax.servlet app / Spring Boot 2 / Tomcat 9? Replace "jakarta.servlet" with "javax.servlet" in the 4 imports.)
 *
 *   FaceIdDropIn.Config c = new FaceIdDropIn.Config();
 *   c.faceidUrl   = "https://faceid.myorg.ac.ke";
 *   c.secretKey   = System.getenv("FACEID_SECRET_KEY");
 *   c.connection  = () -> dataSource.getConnection();       // your existing DataSource / JDBC URL
 *   c.usersTable  = "users";
 *   c.matchColumn = "staff_no";                              // value the admin types into AuraScan "External ID"
 *   c.session.put("user_id", "id");                          // session attribute your password login sets -> column
 *   c.session.put("role", "role");
 *   c.afterLogin  = "/dashboard";
 *
 *   Spring Boot:   @Bean ServletRegistrationBean<FaceIdDropIn> faceid() { return new ServletRegistrationBean<>(new FaceIdDropIn(c), "/faceid/*"); }
 *   Plain servlet: servletContext.addServlet("faceid", new FaceIdDropIn(c)).addMapping("/faceid/*");
 *
 *   Spring Security instead of session attributes?  c.signIn = (req, row) -> { ...put an Authentication in the
 *   SecurityContext exactly like your password login...; return true; };   (see README)
 *
 * Login page (one line):
 *   <script src="https://faceid.myorg.ac.ke/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>
 */
public class FaceIdDropIn extends HttpServlet {

    /** Custom sign-in: receives YOUR user's row (column -> value). Return false to refuse. */
    public interface SignIn { boolean signIn(HttpServletRequest req, Map<String, Object> userRow) throws Exception; }

    public static class Config {
        public String faceidUrl = "";
        public String secretKey = "";
        public Supplier<Connection> connection;           // may throw: wrap SQLException in RuntimeException
        public ConnectionFactory connectionFactory;       // alternative that may throw SQLException
        public String usersTable = "users";
        public String matchColumn = "id";
        public Map<String, String> session = new LinkedHashMap<>();   // session attribute -> column
        public Map<String, Object> sessionFixed = new LinkedHashMap<>();
        public String afterLogin = "/";
        /** Self-service "enable face sign-in": the session attribute that holds the logged-in user, and its column. */
        public String currentUserSessionKey = null;
        public String currentUserColumn = "id";
        public String nameColumn = "name";
        public String emailColumn = "email";
        public SignIn signIn = null;
    }

    public interface ConnectionFactory { Connection get() throws SQLException; }

    private final Config c;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();

    public FaceIdDropIn(Config config) {
        if (config.faceidUrl.isEmpty() || config.secretKey == null || config.secretKey.isEmpty()
                || (config.connection == null && config.connectionFactory == null))
            throw new IllegalArgumentException("AuraScan drop-in: set faceidUrl, secretKey and connection");
        ident(config.usersTable); ident(config.matchColumn);
        for (String col : config.session.values()) ident(col);
        this.c = config;
    }

    @Override
    protected void service(HttpServletRequest req, HttpServletResponse res) throws IOException {
        String path = Optional.ofNullable(req.getPathInfo()).orElse("");
        if (path.isEmpty()) {   // mapped to an exact URL instead of /faceid/*
            String uri = req.getRequestURI();
            path = uri.substring(uri.lastIndexOf('/'));
        }
        String m = req.getMethod();
        try {
            if (path.equals("/login") && m.equals("POST")) login(req, res);
            else if (path.equals("/enable") && (m.equals("GET") || m.equals("POST") || m.equals("DELETE"))) enable(req, res);
            else send(res, 404, Map.of("error", "Not found"));
        } catch (ApiError e) {
            send(res, e.status == 0 || e.status >= 500 ? 502 : 400, Map.of("error", e.getMessage()));
        } catch (Exception e) {
            log("AuraScan drop-in error", e);
            send(res, 500, Map.of("error", "Server error"));
        }
    }

    // ------------------------------------------------------------------ POST /faceid/login {token}
    @SuppressWarnings("unchecked")
    private void login(HttpServletRequest req, HttpServletResponse res) throws Exception {
        Object token = body(req).get("token");
        Map<String, Object> r;
        try {
            r = api("POST", "/token/verify", Map.of("token", token == null ? "" : String.valueOf(token)));
        } catch (ApiError e) {
            send(res, 502, Map.of("error", "Could not reach the AuraScan server. Please use your password."));
            return;
        }
        if (!Boolean.TRUE.equals(r.get("valid"))) {
            send(res, 401, Map.of("error", "Face sign-in failed: " + r.getOrDefault("reason", "not verified") + ". Please try again."));
            return;
        }
        Map<String, Object> p = (Map<String, Object>) r.getOrDefault("payload", Map.of());
        String ext = String.valueOf(Optional.ofNullable(p.get("external_id")).orElse("")).trim();
        Map<String, Object> row = ext.isEmpty() ? null : findRow(c.matchColumn, ext);
        if (row == null) {
            send(res, 403, Map.of("error", "Your face is recognised, but it is not linked to an account here yet. Please contact the administrator."));
            return;
        }
        HttpSession old = req.getSession(false);
        if (old != null) old.invalidate();                      // new session id: no session fixation
        HttpSession s = req.getSession(true);
        if (c.signIn != null) {
            if (!c.signIn.signIn(req, row)) { send(res, 403, Map.of("error", "This account cannot sign in.")); return; }
        } else {
            for (Map.Entry<String, String> e : c.session.entrySet()) s.setAttribute(e.getKey(), get(row, e.getValue()));
            for (Map.Entry<String, Object> e : c.sessionFixed.entrySet()) s.setAttribute(e.getKey(), e.getValue());
        }
        s.setAttribute("faceid_login", Boolean.TRUE);
        send(res, 200, Map.of("ok", true, "redirect", c.afterLogin));
    }

    // ------------------------------------------------------------------ GET/POST/DELETE /faceid/enable
    @SuppressWarnings("unchecked")
    private void enable(HttpServletRequest req, HttpServletResponse res) throws Exception {
        HttpSession s = req.getSession(false);
        Object me = (s == null || c.currentUserSessionKey == null) ? null : s.getAttribute(c.currentUserSessionKey);
        if (me == null && req.getUserPrincipal() != null && c.currentUserSessionKey == null) me = req.getUserPrincipal().getName();
        Map<String, Object> row = me == null ? null : findRow(c.currentUserColumn, String.valueOf(me));
        if (row == null || get(row, c.matchColumn) == null) { send(res, 401, Map.of("error", "Please sign in with your password first.")); return; }
        String ext = String.valueOf(get(row, c.matchColumn));           // from YOUR database, never from the browser
        Map<String, Object> existing = lookup(ext);
        switch (req.getMethod()) {
            case "GET":
                send(res, 200, Map.of("enabled", existing != null));
                return;
            case "DELETE":
                if (existing != null) api("DELETE", "/persons/" + existing.get("id"), null);
                send(res, 200, Map.of("ok", true, "message", "Face sign-in turned off and your face data deleted."));
                return;
            default:
                Object ch = body(req).get("challenge_id");
                if (ch == null || String.valueOf(ch).isEmpty()) { send(res, 400, Map.of("error", "Missing face scan")); return; }
                if (existing != null) {
                    api("POST", "/persons/" + existing.get("id") + "/faces", Map.of("challenge_id", ch));
                } else {
                    Map<String, Object> b = new LinkedHashMap<>();
                    b.put("challenge_id", ch); b.put("external_id", ext); b.put("person_code", ext);
                    b.put("name", String.valueOf(Optional.ofNullable(get(row, c.nameColumn)).orElse(ext)));
                    Object email = get(row, c.emailColumn);
                    if (email != null) b.put("email", String.valueOf(email));
                    api("POST", "/signup", b);
                }
                send(res, 200, Map.of("ok", true, "message", "Face sign-in is now enabled for your account."));
        }
    }

    // ------------------------------------------------------------------ your database (read-only)
    private static String ident(String n) {
        if (n == null || !n.matches("[A-Za-z0-9_.]+")) throw new IllegalArgumentException("Invalid table/column name: " + n);
        return n;
    }

    private Connection connect() throws SQLException {
        return c.connectionFactory != null ? c.connectionFactory.get() : c.connection.get();
    }

    private Map<String, Object> findRow(String column, String value) throws SQLException {
        String sql = "SELECT * FROM " + ident(c.usersTable) + " WHERE " + ident(column) + " = ?";
        try (Connection conn = connect(); PreparedStatement st = conn.prepareStatement(sql)) {
            st.setString(1, value);
            try (ResultSet rs = st.executeQuery()) {
                if (!rs.next()) return null;
                ResultSetMetaData md = rs.getMetaData();
                Map<String, Object> row = new TreeMap<>(String.CASE_INSENSITIVE_ORDER);
                for (int i = 1; i <= md.getColumnCount(); i++) row.put(md.getColumnLabel(i), rs.getObject(i));
                return row;
            }
        }
    }

    private static Object get(Map<String, Object> row, String col) { return row.get(col); }

    // ------------------------------------------------------------------ AuraScan API (secret key)
    static final class ApiError extends RuntimeException {
        final int status;
        ApiError(String m, int s) { super(m); status = s; }
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> lookup(String ext) {
        try {
            Map<String, Object> p = (Map<String, Object>) api("GET", "/persons/lookup?identifier="
                    + URLEncoder.encode(ext, StandardCharsets.UTF_8), null).get("person");
            return p != null && ext.equals(String.valueOf(p.get("external_id"))) ? p : null;
        } catch (ApiError e) {
            if (e.status == 404) return null;
            throw e;
        }
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> api(String method, String path, Map<String, Object> body) {
        String json = body == null ? null : Json.write(body);
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create(c.faceidUrl.replaceAll("/+$", "") + "/api/v1" + path))
                .timeout(Duration.ofSeconds(15)).header("Accept", "application/json").header("X-API-Key", c.secretKey)
                .method(method, json == null ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofString(json));
        if (json != null) b.header("Content-Type", "application/json");
        try {
            HttpResponse<String> r = http.send(b.build(), HttpResponse.BodyHandlers.ofString());
            Object parsed = r.body().isEmpty() ? new LinkedHashMap<>() : Json.parse(r.body());
            Map<String, Object> data = parsed instanceof Map ? (Map<String, Object>) parsed : new LinkedHashMap<>();
            if (r.statusCode() >= 400) {
                Object d = data.getOrDefault("detail", r.body());
                if (d instanceof Map) d = ((Map<String, Object>) d).getOrDefault("message", d);
                throw new ApiError(String.valueOf(d), r.statusCode());
            }
            return data;
        } catch (IOException e) {
            throw new ApiError("Cannot reach AuraScan server", 0);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new ApiError("Interrupted", 0);
        }
    }

    // ------------------------------------------------------------------ helpers
    @SuppressWarnings("unchecked")
    private static Map<String, Object> body(HttpServletRequest req) {
        try {
            String s = new String(req.getInputStream().readNBytes(64 * 1024), StandardCharsets.UTF_8).trim();
            Object o = s.isEmpty() ? null : Json.parse(s);
            return o instanceof Map ? (Map<String, Object>) o : new HashMap<>();
        } catch (Exception e) {
            return new HashMap<>();
        }
    }

    private static void send(HttpServletResponse res, int status, Map<String, Object> body) throws IOException {
        res.setStatus(status);
        res.setContentType("application/json");
        res.setCharacterEncoding("UTF-8");
        res.setHeader("Cache-Control", "no-store");
        res.getWriter().write(Json.write(body));
    }

    /** Tiny JSON reader/writer so the kit has no dependencies. */
    static final class Json {
        private final String s; private int i;
        private Json(String s) { this.s = s; }
        static Object parse(String s) { Json j = new Json(s); j.ws(); return j.val(); }
        private void ws() { while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++; }
        private Object val() {
            ws(); char ch = s.charAt(i);
            if (ch == '{') { i++; Map<String, Object> m = new LinkedHashMap<>(); ws();
                if (s.charAt(i) == '}') { i++; return m; }
                while (true) { ws(); String k = str(); ws(); i++; m.put(k, val()); ws(); if (s.charAt(i++) == '}') return m; } }
            if (ch == '[') { i++; List<Object> l = new ArrayList<>(); ws();
                if (s.charAt(i) == ']') { i++; return l; }
                while (true) { l.add(val()); ws(); if (s.charAt(i++) == ']') return l; } }
            if (ch == '"') return str();
            if (s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (s.startsWith("null", i)) { i += 4; return null; }
            int st = i; while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
            String n = s.substring(st, i);
            return n.contains(".") || n.contains("e") || n.contains("E") ? (Object) Double.parseDouble(n) : (Object) Long.parseLong(n);
        }
        private String str() {
            StringBuilder b = new StringBuilder(); i++;
            while (true) { char ch = s.charAt(i++);
                if (ch == '"') return b.toString();
                if (ch == '\\') { char e = s.charAt(i++);
                    switch (e) { case 'n': b.append('\n'); break; case 't': b.append('\t'); break; case 'r': b.append('\r'); break;
                        case 'b': b.append('\b'); break; case 'f': b.append('\f'); break;
                        case 'u': b.append((char) Integer.parseInt(s.substring(i, i + 4), 16)); i += 4; break; default: b.append(e); }
                } else b.append(ch); }
        }
        static String write(Object o) {
            if (o == null) return "null";
            if (o instanceof String) { StringBuilder b = new StringBuilder("\"");
                for (char ch : ((String) o).toCharArray()) { if (ch == '"' || ch == '\\') b.append('\\').append(ch);
                    else if (ch < 0x20) b.append(String.format("\\u%04x", (int) ch)); else b.append(ch); }
                return b.append('"').toString(); }
            if (o instanceof Map) { StringJoiner j = new StringJoiner(",", "{", "}");
                for (Map.Entry<?, ?> e : ((Map<?, ?>) o).entrySet()) j.add(write(String.valueOf(e.getKey())) + ":" + write(e.getValue()));
                return j.toString(); }
            if (o instanceof Collection) { StringJoiner j = new StringJoiner(",", "[", "]");
                for (Object x : (Collection<?>) o) j.add(write(x)); return j.toString(); }
            if (o instanceof Number || o instanceof Boolean) return String.valueOf(o);
            return write(String.valueOf(o));
        }
    }
}
