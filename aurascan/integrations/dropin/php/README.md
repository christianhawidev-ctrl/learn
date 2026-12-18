# AuraScan drop-in kit: add face sign-in to an EXISTING PHP system

For organisations that already have a working portal or system (school portal, HR, payroll, intranet) and **don't want to change it**.

| Stays exactly the same | Added |
|---|---|
| Their database: the kit only **reads** the users table, never writes to it | One folder: `faceid/` |
| Their users, passwords and password login | One line on the login page |
| Their pages, sessions and permissions | (optional) one line on the profile page |

Works with any PHP system that uses PHP sessions: plain PHP, CodeIgniter-style apps, school management systems and similar. Databases: MySQL / MariaDB, PostgreSQL, SQLite and SQL Server.

---

## Step 1: Copy the folder
Copy the **`faceid`** folder into the website's main folder (next to their `login.php` / `index.php`).

## Step 2: Fill in `faceid/config.php`
This is the only file you edit:

| Setting | What to put |
|---|---|
| `faceid_url` | Address of the AuraScan server, e.g. `https://faceid.myschool.ac.ke` |
| `public_key` | AuraScan → Developers / API → new **public** key, mode **`face_only`** |
| `secret_key` | AuraScan → Developers / API → new **secret** key |
| `db_dsn`, `db_user`, `db_pass` | The same database login their system already uses (look in their `config.php` / `db.php`) |
| `users_table` | Their users table, e.g. `users`, `students`, `staff` |
| `match_column` | The column the admin will type into AuraScan's **External ID**, e.g. `admission_no`, `staff_no`, `id` or `email` |
| `session` | What their password login puts in `$_SESSION`, as `'session key' => 'column'` |
| `after_login` | The page their password login goes to, e.g. `/dashboard.php` |

**How to fill in `session`:** open their login file and find the lines after a successful password check. For example:
```php
$_SESSION['user_id'] = $row['id'];
$_SESSION['role']    = $row['role'];
```
becomes
```php
'session' => ['user_id' => 'id', 'role' => 'role'],
```

## Step 3: Add the button (one line)
In their login page, under the login form:
```php
<?php include __DIR__ . '/faceid/button.php'; ?>
```
If the login page is plain `.html`, use this instead:
```html
<script src="/faceid/button.php"></script>
```
The username/password form stays. The **"Sign in with face"** button appears under it.

---

## Linking people: done by the organisation
The organisation decides who is linked. **No code is needed.**

**Option A: the admin links people in the AuraScan dashboard (recommended)**
1. Open the AuraScan dashboard → **People** → **Add**.
2. Enter the name and, in **External ID**, the person's value from `match_column` (e.g. admission number `ADM-1001`).
3. Do the **live face scan** with the person in front of the camera, then save.

That person can now sign in with their face. They go straight into their existing account, with the same role and permissions as a password login.

**Option B (optional): people turn it on themselves.** Add one line to the profile/account page:
```php
<?php include __DIR__ . '/faceid/enable-button.php'; ?>
```
After signing in with their password, a person clicks **Enable face sign-in** and does a live scan. The link uses their account from the portal's own database, never anything typed in the browser. **Turn off** deletes their face data.

---

## What people see
- **Linked person:** clicks the face button, scans, and lands on the dashboard.
- **Face not enrolled:** "Face not recognised". They use their password as usual.
- **Enrolled in AuraScan but no account in this system:** "Your face is recognised, but it is not linked to an account here yet. Please contact the administrator."
- **AuraScan server down:** the button says face sign-in is unavailable. The password login keeps working.

## Security
- The **secret key** is only used on the server (`login.php`, `enable.php`). It never reaches the browser.
- Each face sign-in token is single-use and expires after 5 minutes.
- The session ID is renewed after a face sign-in.
- The kit never writes to the organisation's database.
- Use HTTPS for both the portal and AuraScan. Browsers only allow the camera on HTTPS or `localhost`.

## Files
| File | Purpose | Edit? |
|---|---|---|
| `config.php` | Settings | **Yes** |
| `button.php` | "Sign in with face" button | No |
| `enable-button.php` | Optional "Enable face sign-in" for the profile page | No |
| `login.php` | Checks the face token with AuraScan and signs the person in | No |
| `enable.php` | Optional self-service link / unlink | No |
| `lib.php`, `FaceIdClient.php` | Helpers | No |
