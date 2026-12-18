(() => {
  const nav = document.querySelector('.admin-nav');
  const toggle = nav.querySelector('.admin-toggle');
  const tools = nav.querySelector('.admin-tools');
  const back = nav.querySelector('[data-back]');

  function closeMenus() {
    if (tools) tools.open = false;
    toggle.setAttribute('aria-expanded', 'false');
  }

  toggle.hidden = false;
  toggle.addEventListener('click', () => {
    const open = toggle.getAttribute('aria-expanded') === 'true';
    toggle.setAttribute('aria-expanded', String(!open));
    if (open && tools) tools.open = false;
  });
  document.addEventListener('click', (event) => {
    if (!nav.contains(event.target)) closeMenus();
  });
  nav.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return;
    if (tools?.open) {
      tools.open = false;
      tools.querySelector('summary').focus();
    } else {
      closeMenus();
      toggle.focus();
    }
  });
  window.addEventListener('pageshow', closeMenus);

  // Conservar el enlace a la sección si se abrió la página desde fuera de la app.
  const navigation = window.navigation;
  const previous = navigation?.currentEntry
    ? navigation.entries()[navigation.currentEntry.index - 1]?.url
    : document.referrer;
  let canGoBack = false;
  if (previous && history.length > 1) {
    const url = new URL(previous);
    if (url.origin === location.origin && !url.pathname.startsWith('/auth/') &&
        url.pathname !== '/' && url.href !== location.href) {
      canGoBack = true;
      back.addEventListener('click', (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        history.back();
      });
    }
  }
  if (!canGoBack && back.href === location.href) back.hidden = true;

  const section = document.getElementById('filter-section');
  const course = document.getElementById('filter-course');
  if (!section || !course) return;
  const choices = [...course.options];
  function updateCourses(event) {
    const selected = course.value;
    const allowed = section.selectedOptions[0].dataset.courses?.split(' ');
    const options = choices.filter((option) =>
      !option.value || !allowed || allowed.includes(option.value) ||
      (event.type === 'pageshow' && option.value === selected)
    );
    course.replaceChildren(...options);
    course.value = options.some((option) => option.value === selected) ? selected : '';
  }
  section.addEventListener('change', updateCourses);
  window.addEventListener('pageshow', updateCourses);
})();
