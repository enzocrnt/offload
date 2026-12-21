// Where the page starts: register each page, then begin.
import { addPage, start } from "./shell.js";
import * as dashboard from "./dashboard.js";
import * as settings from "./settings.js";
import "./toasts.js";
import "./celebrate.js";
import "./tab.js";
import "./setup.js";
import "./share.js";

addPage("dashboard", dashboard);
addPage("settings", settings);
start();
