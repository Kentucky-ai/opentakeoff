// Start-up: pick and load the language first, then start the app (main.jsx). Copy that modules compute when they load
// (menus, column names, labels) then reads the right language. Language: i18n/load.js.
import { adoptAccountLanguage, detectLanguage, loadLanguage } from "./i18n/load.js";

// The Kentucky AI account carries the language chosen in the app or on the platform: adopt it when it answers.
window.addEventListener("otp:account", (e) => { adoptAccountLanguage(e.detail?.profile?.language); });

loadLanguage(detectLanguage()).catch(() => {}).finally(() => import("./main.jsx"));
