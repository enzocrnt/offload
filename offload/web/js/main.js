// Where the page starts: register each page, then begin.
import { addPage, start } from "./shell.js";
import * as dashboard from "./dashboard.js";
import "./toasts.js";
import "./celebrate.js";
import "./tab.js";

addPage("dashboard", dashboard);
start();
