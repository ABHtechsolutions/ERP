import { dataDir, resetSample } from "../src/lib/data/sample.ts";

resetSample();
console.log(`Sample data reset in ${dataDir()}`);
