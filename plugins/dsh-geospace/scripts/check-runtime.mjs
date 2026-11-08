// The default plugin ships UI/Host assets; GIS runtimes are separate archives.
import {access} from 'node:fs/promises';
for(const file of ['host.js','client.js'])await access(new URL('../dist/'+file,import.meta.url));
