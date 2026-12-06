(function () {
  'use strict';

  var root = document.documentElement;
  var header = document.getElementById('header');
  var nav = document.getElementById('nav');
  var burger = document.getElementById('burger');
  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ===== Тема ===== */
  document.getElementById('themeToggle').addEventListener('click', function () {
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    localStorage.setItem('theme', next);
  });

  /* ===== Мобильное меню ===== */
  function setMenu(open) {
    nav.classList.toggle('is-open', open);
    burger.setAttribute('aria-expanded', String(open));
    burger.setAttribute('aria-label', open ? 'Закрыть меню' : 'Открыть меню');
    document.body.style.overflow = open ? 'hidden' : '';
  }
  burger.addEventListener('click', function () {
    setMenu(burger.getAttribute('aria-expanded') !== 'true');
  });
  nav.addEventListener('click', function (e) {
    if (e.target.closest('a')) setMenu(false);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') setMenu(false);
  });
  window.addEventListener('resize', function () {
    if (window.innerWidth > 760) setMenu(false);
  });

  /* ===== Шапка при прокрутке ===== */
  function onScroll() {
    header.classList.toggle('is-scrolled', window.scrollY > 20);
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  /* ===== Подсветка активного пункта меню ===== */
  var links = document.querySelectorAll('.nav__link');
  var sections = Array.prototype.map.call(links, function (l) {
    return document.querySelector(l.getAttribute('href'));
  });
  var navObserver = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      links.forEach(function (l) {
        l.classList.toggle('is-active', l.getAttribute('href') === '#' + entry.target.id);
      });
    });
  }, { rootMargin: '-45% 0px -50% 0px' });
  sections.forEach(function (s) { if (s) navObserver.observe(s); });

  /* ===== Появление блоков и счётчики ===== */
  function animateCount(el) {
    var target = parseInt(el.getAttribute('data-count'), 10);
    if (reduceMotion) { el.textContent = target; return; }
    var start = null;
    var duration = 1400;
    function step(ts) {
      if (!start) start = ts;
      var p = Math.min((ts - start) / duration, 1);
      el.textContent = Math.round(target * (1 - Math.pow(1 - p, 3)));
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  var revealObserver = new IntersectionObserver(function (entries, obs) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      entry.target.classList.add('is-visible');
      entry.target.querySelectorAll('[data-count]').forEach(animateCount);
      obs.unobserve(entry.target);
    });
  }, { threshold: 0.15 });
  document.querySelectorAll('.reveal').forEach(function (el) { revealObserver.observe(el); });

  /* ===== Эффект печати в заголовке ===== */
  var typed = document.getElementById('typed');
  var words = ['frontend-разработчик', 'веб-дизайнер', 'создатель сайтов', 'любитель чистого кода'];
  if (typed && !reduceMotion) {
    var wi = 0, ci = words[0].length, deleting = true;
    setTimeout(function tick() {
      var word = words[wi];
      ci += deleting ? -1 : 1;
      typed.textContent = word.slice(0, ci);
      var delay = deleting ? 45 : 90;
      if (deleting && ci === 0) {
        deleting = false;
        wi = (wi + 1) % words.length;
        delay = 300;
      } else if (!deleting && ci === words[wi].length) {
        deleting = true;
        delay = 2200;
      }
      setTimeout(tick, delay);
    }, 2500);
  }

  /* ===== Фильтр проектов ===== */
  var filters = document.querySelectorAll('.filter');
  var projects = document.querySelectorAll('.project');
  filters.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var f = btn.getAttribute('data-filter');
      filters.forEach(function (b) {
        b.classList.toggle('is-active', b === btn);
        b.setAttribute('aria-pressed', String(b === btn));
      });
      projects.forEach(function (p) {
        var show = f === 'all' || p.getAttribute('data-category') === f;
        p.classList.toggle('is-hidden', !show);
        if (show) p.classList.add('is-visible');
      });
    });
  });

  /* ===== Форма обратной связи ===== */
  var form = document.getElementById('contactForm');
  var success = document.getElementById('formSuccess');
  var CONTACT_EMAIL = 'hello@example.com'; // ← замените на свою почту

  function validate(field) {
    var error = field.parentElement.querySelector('.form__error');
    var msg = '';
    var v = field.value.trim();
    if (field.required && !v) msg = 'Заполните это поле';
    else if (field.type === 'email' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)) msg = 'Введите корректный email';
    else if (field.minLength > 0 && v.length < field.minLength) msg = 'Минимум ' + field.minLength + ' символов';
    error.textContent = msg;
    field.classList.toggle('is-invalid', !!msg);
    field.setAttribute('aria-invalid', String(!!msg));
    return !msg;
  }

  form.querySelectorAll('input, textarea').forEach(function (field) {
    field.addEventListener('blur', function () { validate(field); });
    field.addEventListener('input', function () {
      if (field.classList.contains('is-invalid')) validate(field);
    });
  });

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var fields = form.querySelectorAll('input, textarea');
    var ok = true;
    fields.forEach(function (f) { if (!validate(f)) ok = false; });
    if (!ok) {
      form.querySelector('.is-invalid').focus();
      return;
    }
    var name = document.getElementById('name').value.trim();
    var subject = encodeURIComponent('Сообщение с сайта от ' + name);
    var body = encodeURIComponent(document.getElementById('message').value.trim() + '\n\n— ' + name + ', ' + document.getElementById('email').value.trim());
    window.location.href = 'mailto:' + CONTACT_EMAIL + '?subject=' + subject + '&body=' + body;
    success.hidden = false;
    form.reset();
  });

  /* ===== Год в подвале ===== */
  document.getElementById('year').textContent = new Date().getFullYear();
})();
