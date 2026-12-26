// Where the page starts: register each page, then begin.
import { addPage, start } from "./shell.js";
import * as dashboard from "./dashboard.js";
import * as settings from "./settings.js";
import * as logs from "./logs.js";
import * as about from "./about.js";
import "./toasts.js";
import "./celebrate.js";
import "./tab.js";
import "./setup.js";
import "./share.js";

addPage("dashboard", dashboard);
addPage("settings", settings);
addPage("logs", logs);
addPage("about", about);
sessionStorage.removeItem("offload.tries"); // every file arrived: see the end of index.html
start();
