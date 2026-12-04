document.addEventListener('DOMContentLoaded',()=>{
  document.querySelectorAll('[data-toggle-password]').forEach(btn=>btn.addEventListener('click',()=>{const input=document.getElementById('password');if(!input)return;const show=input.type==='password';input.type=show?'text':'password';btn.textContent=show?'Hide':'Show'}));
  document.querySelectorAll('[data-table-search]').forEach(input=>input.addEventListener('input',()=>{const table=input.closest('.panel').querySelector('tbody');if(!table)return;const q=input.value.toLowerCase();table.querySelectorAll('tr').forEach(row=>row.hidden=!row.innerText.toLowerCase().includes(q))}));
});


// Accessible mobile navigation drawer
 document.addEventListener('DOMContentLoaded',()=>{
   const sidebar=document.getElementById('appSidebar');
   const toggle=document.querySelector('[data-sidebar-toggle]');
   const overlay=document.querySelector('[data-sidebar-close]');
   if(!sidebar||!toggle)return;
   const close=()=>{sidebar.classList.remove('is-open');document.body.classList.remove('nav-open');toggle.setAttribute('aria-expanded','false');toggle.setAttribute('aria-label','Open navigation')};
   const open=()=>{sidebar.classList.add('is-open');document.body.classList.add('nav-open');toggle.setAttribute('aria-expanded','true');toggle.setAttribute('aria-label','Close navigation')};
   toggle.addEventListener('click',()=>sidebar.classList.contains('is-open')?close():open());
   if(overlay)overlay.addEventListener('click',close);
   sidebar.querySelectorAll('a.nav-item').forEach(link=>link.addEventListener('click',close));
   // Close the open drawer when the user swipes from right to left.
   let touchStartX=0, touchStartY=0;
   sidebar.addEventListener('touchstart',event=>{
     if(!sidebar.classList.contains('is-open')||!event.changedTouches.length)return;
     touchStartX=event.changedTouches[0].clientX;
     touchStartY=event.changedTouches[0].clientY;
   },{passive:true});
   sidebar.addEventListener('touchend',event=>{
     if(!sidebar.classList.contains('is-open')||!event.changedTouches.length)return;
     const dx=event.changedTouches[0].clientX-touchStartX;
     const dy=event.changedTouches[0].clientY-touchStartY;
     if(dx < -55 && Math.abs(dx)>Math.abs(dy)*1.2)close();
   },{passive:true});
   document.addEventListener('keydown',event=>{if(event.key==='Escape')close()});
   window.addEventListener('resize',()=>{if(window.innerWidth>700)close()});
 });


// Live team notifications for client content approvals.
document.addEventListener('DOMContentLoaded', () => {
  const stack = document.getElementById('notificationStack');
  if (!stack) return;
  let polling = false;
  const showNotification = (notification) => {
    const card = document.createElement('section');
    card.className = 'team-notification';
    card.setAttribute('role', 'alertdialog');
    const heading = document.createElement('strong');
    heading.className = 'team-notification-title';
    heading.textContent = notification.title || 'New notification';
    const message = document.createElement('p');
    message.textContent = notification.message || '';
    const actions = document.createElement('div');
    actions.className = 'team-notification-actions';
    const view = document.createElement('a');
    view.className = 'btn btn-primary btn-small';
    view.href = notification.url || '/approvals';
    view.textContent = 'View approvals';
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'notification-dismiss';
    close.setAttribute('aria-label', 'Dismiss notification');
    close.textContent = 'Dismiss';
    close.addEventListener('click', () => card.remove());
    actions.append(view, close);
    const mark = document.createElement('span');
    mark.className = 'team-notification-mark';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = '✓';
    card.append(mark, heading, message, actions);
    stack.append(card);
    window.setTimeout(() => { if (card.isConnected) card.classList.add('is-visible'); }, 20);
    window.setTimeout(() => { if (card.isConnected) card.remove(); }, 12000);
  };
  const poll = async () => {
    if (polling || document.hidden) return;
    polling = true;
    try {
      const response = await fetch('/notifications/poll', { credentials: 'same-origin', headers: { 'Accept': 'application/json' } });
      if (response.ok) {
        const data = await response.json();
        (data.notifications || []).forEach(showNotification);
      }
    } catch (error) { /* The next polling cycle retries automatically. */ }
    finally { polling = false; }
  };
  poll();
  window.setInterval(poll, 8000);
});
