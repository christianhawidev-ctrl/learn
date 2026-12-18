<?php
/**
 * Plugin Name:       AuraScan Login
 * Description:       "Sign in with AuraScan" for WordPress, WooCommerce and LMS sites: live face-scan login via single sign-on (OpenID Connect), plus "Enable face sign-in" on user profiles.
 * Version:           1.0.0
 * Requires at least: 5.8
 * Requires PHP:      7.4
 * License:           MIT
 * Text Domain:       faceid-login
 */

if (!defined('ABSPATH')) {
    exit;
}

final class FaceID_Login
{
    const OPT = 'faceid_login';

    public static function init(): void
    {
        $s = new self();
        add_action('admin_menu', [$s, 'menu']);
        add_action('admin_init', [$s, 'register_settings']);
        add_action('rest_api_init', [$s, 'routes']);
        add_action('login_form', [$s, 'login_button']);
        add_action('woocommerce_login_form_end', [$s, 'login_button']);
        add_filter('login_message', [$s, 'login_error_message']);
        add_shortcode('faceid_button', [$s, 'shortcode']);
        add_action('show_user_profile', [$s, 'profile_section']);
        add_action('edit_user_profile', [$s, 'profile_section']);
        add_action('delete_user', [$s, 'on_delete_user']);
    }

    /* ============================== settings ============================== */

    public static function opt(string $k, $default = '')
    {
        $o = get_option(self::OPT, []);

        return isset($o[$k]) && $o[$k] !== '' ? $o[$k] : $default;
    }

    public function menu(): void
    {
        add_options_page('AuraScan Login', 'AuraScan Login', 'manage_options', 'faceid-login', [$this, 'settings_page']);
    }

    public function register_settings(): void
    {
        register_setting('faceid_login', self::OPT, ['sanitize_callback' => function ($v) {
            $out = [];
            foreach (['url', 'client_id', 'client_secret', 'public_key', 'secret_key', 'label', 'default_role', 'match_meta'] as $k) {
                $out[$k] = isset($v[$k]) ? trim(sanitize_text_field($v[$k])) : '';
            }
            $out['url'] = esc_url_raw(rtrim($out['url'], '/'));
            $out['auto_create'] = empty($v['auto_create']) ? 0 : 1;
            if ($out['client_secret'] === '') {
                $out['client_secret'] = self::opt('client_secret');   // keep existing secret if left blank
            }
            if ($out['secret_key'] === '') {
                $out['secret_key'] = self::opt('secret_key');
            }
            delete_transient('faceid_discovery');
            delete_transient('faceid_jwks');

            return $out;
        }]);
    }

    public function settings_page(): void
    {
        $cb = rest_url('faceid/v1/callback'); ?>
        <div class="wrap">
            <h1>AuraScan Login</h1>
            <p><b>Quickest (drop-in):</b> fill in only the AuraScan server URL, <b>Public key</b> and <b>Secret key</b> below, and leave Client ID empty.
            The face scan then runs right on the WordPress login page.</p>
            <p><b>Or single sign-on:</b> in your AuraScan dashboard open <b>Developers / API → Single sign-on</b>, register this site, and use this <b>redirect / callback URL</b>:</p>
            <p><code style="font-size:14px;padding:6px 10px"><?php echo esc_html($cb); ?></code></p>
            <form method="post" action="options.php">
                <?php settings_fields('faceid_login'); ?>
                <table class="form-table" role="presentation">
                    <tr><th>AuraScan server URL</th><td><input class="regular-text" name="<?php echo self::OPT; ?>[url]" value="<?php echo esc_attr(self::opt('url')); ?>" placeholder="https://faceid.myorg.ac.ke"></td></tr>
                    <tr><th>Client ID</th><td><input class="regular-text" name="<?php echo self::OPT; ?>[client_id]" value="<?php echo esc_attr(self::opt('client_id')); ?>" placeholder="fid_..."></td></tr>
                    <tr><th>Client secret</th><td><input class="regular-text" type="password" name="<?php echo self::OPT; ?>[client_secret]" value="" placeholder="<?php echo self::opt('client_secret') ? '•••••••• (saved, leave blank to keep)' : 'fsec_...'; ?>"></td></tr>
                    <tr><th>Button label</th><td><input class="regular-text" name="<?php echo self::OPT; ?>[label]" value="<?php echo esc_attr(self::opt('label', 'Sign in with AuraScan')); ?>"></td></tr>
                    <tr><th>Link people by</th><td><input class="regular-text" name="<?php echo self::OPT; ?>[match_meta]" value="<?php echo esc_attr(self::opt('match_meta')); ?>" placeholder="e.g. member_no, admission_no (optional)">
                        <p class="description">In the AuraScan dashboard, type each person's <b>External ID</b> = their WordPress user ID, username or email,
                        or the value of this user-meta field (e.g. a membership plugin's member number). Nothing in WordPress changes.</p></td></tr>
                    <tr><th>New users</th><td><label><input type="checkbox" name="<?php echo self::OPT; ?>[auto_create]" value="1" <?php checked(self::opt('auto_create', 0), 1); ?>> Create a WordPress account automatically when no user matches</label>
                        <p class="description">Role for new users: <select name="<?php echo self::OPT; ?>[default_role]"><?php wp_dropdown_roles(self::opt('default_role', get_option('default_role', 'subscriber'))); ?></select></p></td></tr>
                    <tr><th colspan="2"><h2 style="margin:0">Keys: drop-in face sign-in, and "Enable face sign-in" on the profile page</h2></th></tr>
                    <tr><th>Public key</th><td><input class="regular-text" name="<?php echo self::OPT; ?>[public_key]" value="<?php echo esc_attr(self::opt('public_key')); ?>" placeholder="pk_..."></td></tr>
                    <tr><th>Secret key</th><td><input class="regular-text" type="password" name="<?php echo self::OPT; ?>[secret_key]" value="" placeholder="<?php echo self::opt('secret_key') ? '•••••••• (saved, leave blank to keep)' : 'sk_...'; ?>"></td></tr>
                </table>
                <?php submit_button(); ?>
            </form>
            <p>Users are matched by: linked AuraScan account → AuraScan <code>external_id</code> = WordPress user ID → email → username. Shortcode: <code>[faceid_button]</code></p>
        </div>
        <?php
    }

    /* ============================== front end ============================== */

    public function button_html(string $redirect_to = ''): string
    {
        if (self::opt('url') && !self::opt('client_id') && self::opt('public_key') && self::opt('secret_key')) {
            // Drop-in mode: face scan right on the login page, no single sign-on registration needed
            static $n = 0;
            $id = 'faceid-wp-' . (++$n);
            $login = add_query_arg(array_filter(['redirect_to' => $redirect_to]), rest_url('faceid/v1/face-login'));

            return '<div id="' . esc_attr($id) . '"></div><script src="' . esc_url(rtrim(self::opt('url'), '/') . '/static/faceid-button.js') . '"'
                . ' data-key="' . esc_attr(self::opt('public_key')) . '" data-login="' . esc_url($login) . '"'
                . ' data-target="#' . esc_attr($id) . '" data-text="' . esc_attr(self::opt('label', 'Sign in with face')) . '"></script>';
        }
        if (!self::opt('url') || !self::opt('client_id')) {
            return '';
        }
        $url = add_query_arg(array_filter(['redirect_to' => $redirect_to]), rest_url('faceid/v1/redirect'));

        return '<p class="faceid-login" style="margin:12px 0 16px"><a href="' . esc_url($url) . '" class="button button-primary button-large" style="width:100%;text-align:center;display:block">🙂 '
            . esc_html(self::opt('label', 'Sign in with AuraScan')) . '</a></p>';
    }

    public function login_button(): void
    {
        echo $this->button_html(isset($_REQUEST['redirect_to']) ? esc_url_raw(wp_unslash($_REQUEST['redirect_to'])) : ''); // phpcs:ignore
    }

    public function shortcode($atts): string
    {
        $a = shortcode_atts(['redirect_to' => ''], $atts);

        return is_user_logged_in() ? '' : $this->button_html($a['redirect_to']);
    }

    public function login_error_message($msg)
    {
        if (!empty($_GET['faceid_error'])) { // phpcs:ignore
            $msg .= '<div id="login_error" class="notice notice-error"><p>' . esc_html(wp_unslash($_GET['faceid_error'])) . '</p></div>'; // phpcs:ignore
        }

        return $msg;
    }

    /* ============================== REST routes ============================== */

    public function routes(): void
    {
        register_rest_route('faceid/v1', '/redirect', ['methods' => 'GET', 'callback' => [$this, 'start'], 'permission_callback' => '__return_true']);
        register_rest_route('faceid/v1', '/callback', ['methods' => 'GET', 'callback' => [$this, 'callback'], 'permission_callback' => '__return_true']);
        register_rest_route('faceid/v1', '/face-login', ['methods' => 'POST', 'callback' => [$this, 'face_login'], 'permission_callback' => '__return_true']);
        register_rest_route('faceid/v1', '/link', [
            'methods' => ['POST', 'DELETE'], 'callback' => [$this, 'link'],
            'permission_callback' => function () { return is_user_logged_in(); },
        ]);
    }

    /** Drop-in mode: one-time token from the face button -> verify with the secret key -> WordPress login cookie. */
    public function face_login(WP_REST_Request $req)
    {
        $out = function ($status, $data) {
            $r = new WP_REST_Response($data, $status);
            $r->header('Cache-Control', 'no-store');

            return $r;
        };
        $params = $req->get_json_params();
        $token = is_array($params) && isset($params['token']) ? (string) $params['token'] : '';
        $res = wp_remote_post(rtrim(self::opt('url'), '/') . '/api/v1/token/verify', [
            'timeout' => 15,
            'headers' => ['X-API-Key' => self::opt('secret_key'), 'Content-Type' => 'application/json'],
            'body' => wp_json_encode(['token' => $token]),
        ]);
        if (is_wp_error($res) || wp_remote_retrieve_response_code($res) >= 500) {
            return $out(502, ['error' => 'Could not reach the AuraScan server. Please use your password.']);
        }
        $d = json_decode(wp_remote_retrieve_body($res), true);
        if (!is_array($d) || empty($d['valid'])) {
            return $out(401, ['error' => 'Face sign-in failed: ' . (is_array($d) && !empty($d['reason']) ? $d['reason'] : 'not verified') . '. Please try again.']);
        }
        $p = (array) ($d['payload'] ?? []);
        $user = $this->find_user(['sub' => (string) ($p['sub'] ?? ''), 'external_id' => (string) ($p['external_id'] ?? ''),
                                  'email' => (string) ($p['email'] ?? ''), 'preferred_username' => (string) ($p['username'] ?? ''),
                                  'name' => (string) ($p['name'] ?? '')]);
        if (!$user) {
            return $out(403, ['error' => 'Your face is recognised, but it is not linked to an account here yet. Please contact the administrator.']);
        }
        wp_set_current_user($user->ID);
        wp_set_auth_cookie($user->ID, false, is_ssl());
        do_action('wp_login', $user->user_login, $user);
        $to = (string) $req->get_param('redirect_to');
        $to = $to !== '' ? wp_validate_redirect($to, admin_url()) : '';

        return $out(200, ['ok' => true, 'redirect' => $to ?: admin_url()]);
    }

    public function start(WP_REST_Request $req)
    {
        $d = $this->discovery();
        if (is_wp_error($d)) {
            $this->fail('AuraScan server is not reachable.');
        }
        $state = self::rand(24);
        $nonce = self::rand(24);
        $verifier = self::rand(48);
        $redirect_to = wp_validate_redirect((string) $req->get_param('redirect_to'), admin_url());
        set_transient('faceid_st_' . $state, compact('nonce', 'verifier', 'redirect_to'), 15 * MINUTE_IN_SECONDS);
        setcookie('faceid_state', $state, ['expires' => time() + 900, 'path' => '/', 'secure' => is_ssl(), 'httponly' => true, 'samesite' => 'Lax']);

        $url = $d['authorization_endpoint'] . '?' . http_build_query([
            'response_type' => 'code', 'client_id' => self::opt('client_id'), 'redirect_uri' => rest_url('faceid/v1/callback'),
            'scope' => 'openid profile email', 'state' => $state, 'nonce' => $nonce,
            'code_challenge' => self::b64u(hash('sha256', $verifier, true)), 'code_challenge_method' => 'S256',
        ]);
        wp_redirect($url); // external redirect to the trusted AuraScan server
        exit;
    }

    public function callback(WP_REST_Request $req)
    {
        $state = (string) $req->get_param('state');
        $saved = $state ? get_transient('faceid_st_' . $state) : false;
        if ($state) {
            delete_transient('faceid_st_' . $state);
        }
        if ($req->get_param('error')) {
            $this->fail($req->get_param('error') === 'access_denied' ? 'Sign-in was cancelled.' : 'AuraScan sign-in failed.');
        }
        if (!$saved || empty($_COOKIE['faceid_state']) || !hash_equals((string) $_COOKIE['faceid_state'], $state)) {
            $this->fail('Your sign-in session expired. Please try again.');
        }
        $d = $this->discovery();
        $resp = wp_remote_post($d['token_endpoint'], [
            'timeout' => 15,
            'headers' => ['Authorization' => 'Basic ' . base64_encode(rawurlencode(self::opt('client_id')) . ':' . rawurlencode(self::opt('client_secret')))],
            'body' => ['grant_type' => 'authorization_code', 'code' => (string) $req->get_param('code'),
                       'redirect_uri' => rest_url('faceid/v1/callback'), 'code_verifier' => $saved['verifier']],
        ]);
        $tok = is_wp_error($resp) ? [] : json_decode(wp_remote_retrieve_body($resp), true);
        if (empty($tok['id_token'])) {
            $this->fail('Could not complete AuraScan sign-in.');
        }
        $claims = $this->verify_id_token($tok['id_token'], $saved['nonce']);
        if (is_wp_error($claims)) {
            $this->fail('AuraScan sign-in could not be verified.');
        }

        $user = $this->find_user($claims);
        if (!$user) {
            $this->fail('Your face was recognised, but no account on this site is linked to it.');
        }
        update_user_meta($user->ID, 'faceid_person_id', (string) $claims['sub']);
        wp_set_current_user($user->ID);
        wp_set_auth_cookie($user->ID, false, is_ssl());
        do_action('wp_login', $user->user_login, $user);
        setcookie('faceid_state', '', ['expires' => time() - 3600, 'path' => '/']);
        wp_safe_redirect(apply_filters('login_redirect', $saved['redirect_to'] ?: admin_url(), $saved['redirect_to'], $user));
        exit;
    }

    /** POST {challenge_id}: enable face sign-in for the current user. DELETE: turn off and erase face data. */
    public function link(WP_REST_Request $req)
    {
        $u = wp_get_current_user();
        if ($req->get_method() === 'DELETE') {
            $pid = get_user_meta($u->ID, 'faceid_person_id', true);
            if ($pid) {
                $this->api('DELETE', '/persons/' . rawurlencode($pid));
                delete_user_meta($u->ID, 'faceid_person_id');
            }

            return ['ok' => true, 'message' => 'Face sign-in turned off and your face data deleted.'];
        }
        $r = $this->api('POST', '/signup', [
            'challenge_id' => (string) $req->get_param('challenge_id'),
            'name' => $u->display_name ?: $u->user_login, 'email' => $u->user_email, 'external_id' => (string) $u->ID,
        ]);
        if (is_wp_error($r)) {
            return new WP_REST_Response(['message' => $r->get_error_message()], 400);
        }
        update_user_meta($u->ID, 'faceid_person_id', (string) $r['person']['id']);

        return ['ok' => true, 'message' => 'Face sign-in is now enabled.'];
    }

    public function on_delete_user($user_id): void
    {
        $pid = get_user_meta($user_id, 'faceid_person_id', true);
        if ($pid && self::opt('secret_key')) {
            $this->api('DELETE', '/persons/' . rawurlencode($pid));   // erase biometric data with the account
        }
    }

    /* ============================== profile page ============================== */

    public function profile_section($user): void
    {
        if (!self::opt('public_key') || !self::opt('secret_key') || (int) $user->ID !== get_current_user_id()) {
            return;
        }
        $on = (bool) get_user_meta($user->ID, 'faceid_person_id', true); ?>
        <h2>Face sign-in</h2>
        <table class="form-table" role="presentation"><tr><th>AuraScan</th><td id="faceid-box">
            <span id="faceid-on" style="<?php echo $on ? '' : 'display:none'; ?>">✅ Enabled <button type="button" class="button" id="faceid-disable">Turn off</button></span>
            <button type="button" class="button button-primary" id="faceid-enable" style="<?php echo $on ? 'display:none' : ''; ?>">🙂 Enable face sign-in</button>
            <p class="description">A short live face scan (look straight, turn left and right). Your face data stays on your organisation's AuraScan server.</p>
        </td></tr></table>
        <script src="<?php echo esc_url(self::opt('url') . '/static/faceauth.js'); ?>"></script>
        <script>
        (function () {
            const fa = new FaceAuth({ apiUrl: <?php echo wp_json_encode(self::opt('url')); ?>, apiKey: <?php echo wp_json_encode(self::opt('public_key')); ?>, appName: <?php echo wp_json_encode(get_bloginfo('name')); ?> });
            const H = { 'Content-Type': 'application/json', 'X-WP-Nonce': <?php echo wp_json_encode(wp_create_nonce('wp_rest')); ?> };
            const url = <?php echo wp_json_encode(rest_url('faceid/v1/link')); ?>;
            const show = (on) => { document.getElementById('faceid-on').style.display = on ? '' : 'none'; document.getElementById('faceid-enable').style.display = on ? 'none' : ''; };
            document.getElementById('faceid-enable').onclick = async () => {
                try { const s = await fa.scan({ title: 'Set up face sign-in' });
                      const r = await fetch(url, { method: 'POST', headers: H, credentials: 'same-origin', body: JSON.stringify({ challenge_id: s.challenge_id }) });
                      const d = await r.json(); alert(d.message); if (r.ok) show(true);
                } catch (e) { if (e.code !== 'cancelled') alert(e.message); }
            };
            document.getElementById('faceid-disable').onclick = async () => {
                if (!confirm('Turn off face sign-in and delete your face data?')) return;
                const r = await fetch(url, { method: 'DELETE', headers: H, credentials: 'same-origin' }); const d = await r.json(); alert(d.message); if (r.ok) show(false);
            };
        })();
        </script>
        <?php
    }

    /* ============================== helpers ============================== */

    private function find_user(array $c)
    {
        if (!empty($c['sub'])) {
            $q = get_users(['meta_key' => 'faceid_person_id', 'meta_value' => (string) $c['sub'], 'number' => 1]);
            if ($q) {
                return $q[0];
            }
        }
        $ext = isset($c['external_id']) ? trim((string) $c['external_id']) : '';
        if ($ext !== '') {
            $meta = self::opt('match_meta');
            if ($meta !== '' && ($q = get_users(['meta_key' => $meta, 'meta_value' => $ext, 'number' => 1]))) {
                return $q[0];
            }
            if (ctype_digit($ext) && ($u = get_user_by('id', (int) $ext))) {
                return $u;
            }
            if (($u = get_user_by('login', $ext)) || (is_email($ext) && ($u = get_user_by('email', $ext)))) {
                return $u;
            }
        }
        if (!empty($c['email']) && ($u = get_user_by('email', $c['email']))) {
            return $u;
        }
        if (!empty($c['preferred_username']) && ($u = get_user_by('login', $c['preferred_username']))) {
            return $u;
        }
        if (self::opt('auto_create', 0) && !empty($c['email'])) {
            $login = sanitize_user($c['preferred_username'] ?? strstr($c['email'], '@', true), true) ?: 'faceid_' . $c['sub'];
            while (username_exists($login)) {
                $login .= wp_rand(0, 9);
            }
            $id = wp_insert_user(['user_login' => $login, 'user_email' => $c['email'], 'display_name' => $c['name'] ?? $login,
                                  'first_name' => $c['given_name'] ?? '', 'last_name' => $c['family_name'] ?? '',
                                  'user_pass' => wp_generate_password(32), 'role' => self::opt('default_role', get_option('default_role', 'subscriber'))]);

            return is_wp_error($id) ? null : get_user_by('id', $id);
        }

        return null;
    }

    private function fail(string $msg): void
    {
        wp_safe_redirect(add_query_arg('faceid_error', rawurlencode($msg), wp_login_url()));
        exit;
    }

    private function discovery()
    {
        $d = get_transient('faceid_discovery');
        if ($d) {
            return $d;
        }
        $r = wp_remote_get(self::opt('url') . '/.well-known/openid-configuration', ['timeout' => 10]);
        if (is_wp_error($r) || wp_remote_retrieve_response_code($r) !== 200) {
            return new WP_Error('faceid', 'Discovery failed');
        }
        $d = json_decode(wp_remote_retrieve_body($r), true);
        set_transient('faceid_discovery', $d, HOUR_IN_SECONDS);

        return $d;
    }

    private function verify_id_token(string $jwt, string $nonce)
    {
        $p = explode('.', $jwt);
        if (count($p) !== 3) {
            return new WP_Error('faceid', 'Malformed');
        }
        $h = json_decode(self::b64d($p[0]), true);
        $c = json_decode(self::b64d($p[1]), true);
        $d = $this->discovery();
        $jwks = get_transient('faceid_jwks');
        if (!$jwks) {
            $jwks = json_decode(wp_remote_retrieve_body(wp_remote_get($d['jwks_uri'], ['timeout' => 10])), true);
            set_transient('faceid_jwks', $jwks, HOUR_IN_SECONDS);
        }
        $pem = null;
        foreach ($jwks['keys'] ?? [] as $k) {
            if (($k['kid'] ?? '') === ($h['kid'] ?? '')) {
                $pem = self::jwk_to_pem($k['n'], $k['e']);
            }
        }
        if (($h['alg'] ?? '') !== 'RS256' || !$pem || openssl_verify($p[0] . '.' . $p[1], self::b64d($p[2]), $pem, OPENSSL_ALGO_SHA256) !== 1) {
            delete_transient('faceid_jwks');

            return new WP_Error('faceid', 'Bad signature');
        }
        if (($c['iss'] ?? '') !== $d['issuer'] || !in_array(self::opt('client_id'), (array) ($c['aud'] ?? []), true)
            || ($c['exp'] ?? 0) < time() - 60 || !hash_equals($nonce, (string) ($c['nonce'] ?? ''))) {
            return new WP_Error('faceid', 'Invalid claims');
        }

        return $c;
    }

    private function api(string $method, string $path, ?array $body = null)
    {
        $r = wp_remote_request(self::opt('url') . '/api/v1' . $path, [
            'method' => $method, 'timeout' => 20,
            'headers' => ['X-API-Key' => self::opt('secret_key'), 'Content-Type' => 'application/json'],
            'body' => $body === null ? null : wp_json_encode($body),
        ]);
        if (is_wp_error($r)) {
            return $r;
        }
        $data = json_decode(wp_remote_retrieve_body($r), true) ?: [];
        if (wp_remote_retrieve_response_code($r) >= 400) {
            $m = $data['detail'] ?? 'AuraScan error';

            return new WP_Error('faceid', is_array($m) ? ($m['message'] ?? wp_json_encode($m)) : $m);
        }

        return $data;
    }

    private static function rand(int $n): string
    {
        return self::b64u(random_bytes($n));
    }

    private static function b64u(string $b): string
    {
        return rtrim(strtr(base64_encode($b), '+/', '-_'), '=');
    }

    private static function b64d(string $s): string
    {
        return base64_decode(strtr($s, '-_', '+/') . str_repeat('=', (4 - strlen($s) % 4) % 4));
    }

    private static function jwk_to_pem(string $n, string $e): string
    {
        $len = function ($l) {
            if ($l < 0x80) {
                return chr($l);
            }
            $b = ltrim(pack('N', $l), "\0");

            return chr(0x80 | strlen($b)) . $b;
        };
        $int = function ($b) use ($len) {
            if (ord($b[0]) > 0x7F) {
                $b = "\0" . $b;
            }

            return "\x02" . $len(strlen($b)) . $b;
        };
        $rsa = $int(self::b64d($n)) . $int(self::b64d($e));
        $rsa = "\x30" . $len(strlen($rsa)) . $rsa;
        $bits = "\x03" . $len(strlen($rsa) + 1) . "\0" . $rsa;
        $alg = "\x30\x0d\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01\x05\x00";
        $spki = "\x30" . $len(strlen($alg . $bits)) . $alg . $bits;

        return "-----BEGIN PUBLIC KEY-----\n" . chunk_split(base64_encode($spki), 64, "\n") . "-----END PUBLIC KEY-----\n";
    }
}

FaceID_Login::init();
