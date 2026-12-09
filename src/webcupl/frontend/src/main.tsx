// SPDX-License-Identifier: BSD-2-Clause
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import App from './App';
import { createLocalBackend } from './local_backend';
import './style.css';
const backend = createLocalBackend(__LINCUPL_VERSION__, {
  url: new URL(location.href),
  fetch: window.fetch.bind(window),
  storage: {
    getItem: (key) => sessionStorage.getItem(key),
    setItem: (key, value) => sessionStorage.setItem(key, value),
  },
  replaceUrl: (url) => history.replaceState(null, '', url),
});
createRoot(document.getElementById('root')!).render(<App backend={backend} />);
