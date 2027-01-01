import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { load_dotenv_into_process } from "./dotenv.mjs";

const starter_root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
load_dotenv_into_process(starter_root);

await import("../dist/server/entry.mjs");
