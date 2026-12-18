@props([
    'mode' => 'sso',                 // 'sso' = redirect to AuraScan hosted page (recommended) · 'face' = popup on this page (JS SDK)
    'label' => 'Sign in with AuraScan',
    'class' => '',
])
@if ($mode === 'sso')
<a href="{{ route('faceid.redirect') }}" {{ $attributes->merge(['class' => 'faceid-btn ' . $class]) }}
   style="display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:11px 18px;border-radius:10px;background:#4f46e5;color:#fff;font-weight:600;text-decoration:none;font-family:inherit">
    <span aria-hidden="true">🙂</span> {{ $label }}
</a>
@else
<button type="button" data-faceid-login {{ $attributes->merge(['class' => 'faceid-btn ' . $class]) }}
        style="display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:11px 18px;border-radius:10px;background:#4f46e5;color:#fff;font-weight:600;border:0;cursor:pointer;font-family:inherit">
    <span aria-hidden="true">🙂</span> {{ $label }}
</button>
@once
<script src="{{ rtrim(config('faceid.url'), '/') }}/static/faceauth.js"></script>
<script>
document.addEventListener('click', async function (e) {
    const btn = e.target.closest('[data-faceid-login]');
    if (!btn) return;
    const fa = new FaceAuth({ apiUrl: @json(rtrim(config('faceid.url'), '/')), apiKey: @json(config('faceid.public_key')), appName: @json(config('app.name')) });
    try {
        const r = await fa.login({ method: "face", faceOnly: true });
        if (!r.verified) return;
        const res = await fetch(@json(route('faceid.token')), {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', 'Accept': 'application/json', 'X-CSRF-TOKEN': @json(csrf_token()) },
            body: JSON.stringify({ token: r.token })
        });
        const d = await res.json();
        if (res.ok) location.href = d.redirect; else alert(d.message || 'Sign-in failed');
    } catch (err) { if (err.code !== 'cancelled') alert(err.message); }
});
</script>
@endonce
@endif
