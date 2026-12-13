import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const file = (path) => readFile(new URL('../' + path, import.meta.url));

test('Turkish install metadata stays on the same origin and scoped to the app', async () => {
    const index = (await file('index.html')).toString();
    const manifest = JSON.parse(await file('public/aura.webmanifest'));
    assert.match(index, /rel="manifest" href="%BASE_URL%aura\.webmanifest"/);
    assert.match(index, /rel="apple-touch-icon" sizes="180x180"/);
    assert.doesNotMatch(index, /user-scalable=no/);
    assert.equal(manifest.lang, 'tr');
    assert.equal(manifest.display, 'standalone');
    for (const id of ['id', 'start_url', 'scope']) assert.equal(manifest[id], './');
    for (const [asset, side] of [...manifest.icons.map(icon => [icon.src, +icon.sizes.split('x')[0]]), ['./app-icons/aura-180.png', 180]]) {
        assert.match(asset, /^\.\/app-icons\/aura-\d+\.png$/);
        const png = await file('public/' + asset.slice(2));
        assert.equal(png.readUInt32BE(16), side);
        assert.equal(png.readUInt32BE(20), side);
    }
});
