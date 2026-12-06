// The app follows the operating system's light or dark setting and switches live when it changes.
// index.html sets the class before first paint; this keeps it in sync afterwards.
const query = "(prefers-color-scheme: dark)";
const THEME_COLOR = { light: "#f8f9fc", dark: "#0d1017" };

function apply(dark: boolean) {
  document.documentElement.classList.toggle("dark", dark);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? THEME_COLOR.dark : THEME_COLOR.light);
}

export function followSystemTheme() {
  const media = window.matchMedia(query);
  apply(media.matches);
  media.addEventListener("change", (event) => apply(event.matches));
}
