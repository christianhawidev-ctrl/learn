# AuraScan face verification for LearnLive

The combined project includes LearnLive's AuraScan integration. It adds:

- a live head-turn scan during face registration;
- 1:1 face verification for the signed-in LearnLive account;
- server-verified lesson check-in proofs;
- email + live-face sign-in when AuraScan is enabled.

LearnLive's original three-photo registration and check-in flow remains the fallback when AuraScan is not configured or is offline. No LearnLive database changes are required. LearnLive people are linked to AuraScan with `external_id = learnlive:<supabase user id>` and group `LearnLive`.

## Combined local setup

1. Start the combined app with `npm run start:combined`.
2. Sign in to AuraScan at `/` and create public and secret API keys under **Developers / API**.
3. Add these **server-only** values to the environment before starting:

   ```bash
   AURASCAN_URL=http://127.0.0.1:8000
   AURASCAN_BROWSER_URL=
   AURASCAN_PUBLIC_KEY=pk_...
   AURASCAN_SECRET_KEY=sk_...
   ```

   The empty browser URL is intentional: browser scans use the same origin and the combined server proxies them to AuraScan. `AURASCAN_SECRET_KEY` must never be exposed through a `VITE_` variable.
4. Configure LearnLive's Supabase URL and keys as described in `README.md`.
5. Restart and test face registration, sign-in, and a lesson check-in.

For a remotely hosted AuraScan instance, set `AURASCAN_INTERNAL_URL` to its server-to-server address and `AURASCAN_BROWSER_URL` to its public HTTPS address. The combined launcher otherwise defaults to its own internal AuraScan process.

## Privacy and security

Face images and embeddings are sensitive personal data. Get consent, provide guardian consent where required, tell users where face data is stored, and provide a way to delete it. Change AuraScan's default administrator password, restrict allowed origins in production, and use HTTPS for camera access. See `aurascan/INTEGRATION.md` for the complete integration guide.
