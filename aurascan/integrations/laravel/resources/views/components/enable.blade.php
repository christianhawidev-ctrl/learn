@props(['enabled' => null])
@php($on = $enabled ?? (bool) (auth()->user()?->faceid_person_id ?? false))
<div {{ $attributes->merge(['class' => 'faceid-enable']) }} data-faceid-enable data-on="{{ $on ? '1' : '0' }}">
    <button type="button" data-faceid-on style="{{ $on ? 'display:none;' : '' }}padding:10px 16px;border-radius:10px;background:#4f46e5;color:#fff;border:0;font-weight:600;cursor:pointer">🙂 Enable face sign-in</button>
    <span data-faceid-status style="{{ $on ? '' : 'display:none;' }}color:#166534;font-weight:600">✓ Face sign-in is enabled</span>
    <button type="button" data-faceid-off style="{{ $on ? '' : 'display:none;' }}margin-left:10px;padding:8px 12px;border-radius:10px;background:#fff;border:1px solid #e2e8f0;cursor:pointer">Turn off</button>
</div>
@once
<script src="{{ rtrim(config('faceid.url'), '/') }}/static/faceauth.js"></script>
<script>
(function () {
    const H = { 'Content-Type': 'application/json', 'Accept': 'application/json', 'X-CSRF-TOKEN': @json(csrf_token()) };
    const fa = new FaceAuth({ apiUrl: @json(rtrim(config('faceid.url'), '/')), apiKey: @json(config('faceid.public_key')), appName: @json(config('app.name')) });
    const set = (box, on) => { box.querySelector('[data-faceid-on]').style.display = on ? 'none' : '';
        box.querySelector('[data-faceid-status]').style.display = on ? '' : 'none'; box.querySelector('[data-faceid-off]').style.display = on ? '' : 'none'; };
    document.addEventListener('click', async function (e) {
        const box = e.target.closest('[data-faceid-enable]'); if (!box) return;
        try {
            if (e.target.closest('[data-faceid-on]')) {
                const scan = await fa.scan({ title: 'Set up face sign-in' });        // LIVE head-turn scan
                const r = await fetch(@json(route('faceid.link')), { method: 'POST', credentials: 'same-origin', headers: H, body: JSON.stringify({ challenge_id: scan.challenge_id }) });
                const d = await r.json(); alert(d.message); if (r.ok) set(box, true);
            } else if (e.target.closest('[data-faceid-off]')) {
                if (!confirm('Turn off face sign-in and delete your face data?')) return;
                const r = await fetch(@json(route('faceid.unlink')), { method: 'DELETE', credentials: 'same-origin', headers: H });
                const d = await r.json(); alert(d.message); if (r.ok) set(box, false);
            }
        } catch (err) { if (err.code !== 'cancelled') alert(err.message); }
    });
})();
</script>
@endonce
