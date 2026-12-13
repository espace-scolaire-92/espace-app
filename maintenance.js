'use strict';
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js', {updateViaCache:'none'}).catch(() => {});
const boxes = ['horaires', 'consignes', 'sac'].map(id => document.getElementById(id));
const key = 'espace-checklist-preparation-v1';
const status = document.getElementById('status');
try {
  const saved = localStorage.getItem(key);
  if (saved && /^[01]{3}$/.test(saved)) boxes.forEach((box,i) => box.checked = saved[i] === '1');
  status.textContent = 'Coches enregistrées sur cet appareil uniquement.';
} catch { status.textContent = 'Coches temporaires sur cette page.'; }
function save() {
  try { localStorage.setItem(key, boxes.map(box => box.checked ? '1' : '0').join('')); status.textContent = 'Coches enregistrées sur cet appareil uniquement.'; }
  catch { status.textContent = 'Coches temporaires sur cette page.'; }
}
boxes.forEach(box => box.addEventListener('change', save));
document.getElementById('reset').addEventListener('click', () => { boxes.forEach(box => box.checked = false); save(); });
const sectionText = {
  today: ['Emploi du temps', 'Aucun emploi du temps n’est chargé dans Espace. Consulte tes horaires et tes salles dans Pronote.'],
  hw: ['Devoirs', 'Tes devoirs et les consignes ne sont pas chargés dans Espace. Retrouve-les dans Pronote.'],
  viesco: ['Vie scolaire', 'Les informations de vie scolaire ne sont pas chargées dans Espace. Consulte-les dans Pronote.'],
  disc: ['Communication', 'Aucun message n’est chargé dans Espace. Consulte tes messages dans Pronote.'],
  chat: ['Assistant', 'L’assistant ne peut pas consulter tes informations Pronote. Aucune question n’est envoyée depuis cette page.']
};
const nav = [...document.querySelectorAll('#tabbar .tab')];
const home = [...document.querySelectorAll('[data-home]')];
const empty = document.getElementById('section-empty');
const heading = document.getElementById('section-title');
function select(view, focus) {
  const details = sectionText[view];
  home.slice(1).forEach(el=>el.hidden = !!details);
  empty.hidden = !details;
  if (details) { heading.textContent = details[0]; document.getElementById('section-note').textContent = details[1]; }
  nav.forEach(tab=>{
    const active = tab.dataset.view === view;
    tab.classList.toggle('on',active);
    if (active) tab.setAttribute('aria-current','page'); else tab.removeAttribute('aria-current');
  });
  if (focus && details) heading.focus();
}
nav.forEach(tab=>tab.addEventListener('click',()=>select(tab.dataset.view,true)));
