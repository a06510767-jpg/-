// переключение темы, выбор сохраняется в localStorage
const themeBtn = document.getElementById('theme-btn');

if (localStorage.getItem('theme') === 'dark') {
  document.body.classList.add('dark');
}

themeBtn.addEventListener('click', () => {
  document.body.classList.toggle('dark');
  const isDark = document.body.classList.contains('dark');
  localStorage.setItem('theme', isDark ? 'dark' : 'light');
});

document.getElementById('year').textContent = new Date().getFullYear();
