"""Temporary offline landing page. No app backend or background workers."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
PAGE = Path(__file__).with_name('maintenance.html')
HEADERS = {
    'Cache-Control': 'no-store',
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
}


@app.get('/')
@app.get('/login')
async def landing():
    return FileResponse(PAGE, media_type='text/html', headers=HEADERS)


@app.get('/health')
async def health():
    return Response('ok', media_type='text/plain', headers=HEADERS)


@app.get('/maintenance.js')
async def maintenance_script():
    return Response("if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js', {updateViaCache:'none'}).catch(() => {});", media_type='application/javascript', headers=HEADERS)


@app.get('/sw.js')
async def service_worker():
    return Response('''self.addEventListener('install', e => e.waitUntil(self.skipWaiting()));
self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const key of await caches.keys()) { if (key.startsWith('espace-')) await caches.delete(key); }
  await self.clients.claim();
  const tabs = await self.clients.matchAll({type:'window'});
  for (const tab of tabs) {
    const p = new URL(tab.url).pathname;
    if (p === '/' || p === '/login') tab.navigate('/').catch(() => {});
  }
})()));
''', media_type='application/javascript', headers=HEADERS)
