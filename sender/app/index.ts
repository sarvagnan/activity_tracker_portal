// oxlint-disable-next-line import/no-unassigned-import -- Importing this module registers the background task before the app starts.
import "./src/background/polling-task.ts";
import { registerRootComponent } from "expo";
import App from "./App.tsx";

registerRootComponent(App);
