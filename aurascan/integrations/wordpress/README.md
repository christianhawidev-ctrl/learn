# AuraScan Login for WordPress / WooCommerce

1. Zip the `faceid-login` folder and upload it in **Plugins → Add New → Upload**, or copy it into `wp-content/plugins/`. Then activate it.
2. **Settings → AuraScan Login**: enter the AuraScan URL, client ID and secret (Single sign-on), plus the public and secret keys (API keys).
3. Copy the **Redirect URL** shown on that page into AuraScan → Developers / API → Single sign-on.

What you get:
- A "Sign in with AuraScan" button on `wp-login.php` and the WooCommerce My Account login.
- Shortcode `[faceid_button]` for any page.
- **Users → Profile → "Enable face sign-in"**: a live face scan links the person to their WordPress account. "Turn off" deletes their face data.
- Deleting a WordPress user also deletes their face data in AuraScan.
- Optional: create WordPress accounts automatically for AuraScan members (off by default).
