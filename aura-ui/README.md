# React + TypeScript + Vite

This template provides a minimal setup to get React working in Vite with HMR and some ESLint rules.

Currently, two official plugins are available:

- [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react) uses [Oxc](https://oxc.rs)
- [@vitejs/plugin-react-swc](https://github.com/vitejs/vite-plugin-react/blob/main/packages/plugin-react-swc) uses [SWC](https://swc.rs/)

## React Compiler

The React Compiler is not enabled on this template because of its impact on dev & build performances. To add it, see [this documentation](https://react.dev/learn/react-compiler/installation).

## Expanding the ESLint configuration

If you are developing a production application, we recommend updating the configuration to enable type-aware lint rules:

```js
export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...

      // Remove tseslint.configs.recommended and replace with this
      tseslint.configs.recommendedTypeChecked,
      // Alternatively, use this for stricter rules
      tseslint.configs.strictTypeChecked,
      // Optionally, add this for stylistic rules
      tseslint.configs.stylisticTypeChecked,

      // Other configs...
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

You can also install [eslint-plugin-react-x](https://npmx.dev/package/eslint-plugin-react-x) and [eslint-plugin-react-dom](https://npmx.dev/package/eslint-plugin-react-dom) for React-specific lint rules:

```js
// eslint.config.js
import reactX from 'eslint-plugin-react-x'
import reactDom from 'eslint-plugin-react-dom'

export default defineConfig([
  globalIgnores(['dist']),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      // Other configs...
      // Enable lint rules for React
      reactX.configs['recommended-typescript'],
      // Enable lint rules for React DOM
      reactDom.configs.recommended,
    ],
    languageOptions: {
      parserOptions: {
        project: ['./tsconfig.node.json', './tsconfig.app.json'],
        tsconfigRootDir: import.meta.dirname,
      },
      // other options...
    },
  },
])

```

## Birleşik Windows test adayı (AURA-025)

Bu aday mevcut sohbeti, görev kartlarını, hesap sonucunu, düzenlenebilir taslağı,
iptali ve sohbet geçmişini aynı derlenmiş Electron arayüzünde açar. Normal AURA
kurulumunu değiştirmez ve NTFS ayarları, başlangıç kaydı veya harici servis kurmaz.

- Ayrı bir AURA Core test sürecini yalnızca IPv4 loopback üzerinde, kendi test
  verisi ve bearer yetkisiyle başlat. Çalışan üretim Core'u kullanma.
- Bu çalışma kopyasının `aura-ui` dizininde kilitli bağımlılıkları `npm ci` ile
  yükle, ardından `npm run build` çalıştır. Harici API taban adresi ayarlama.
- Aynı terminalin işlem ortamında izole Core'un
  `AURA_API_BEARER_TOKEN` değerini tanımla. Anahtarı komut argümanı, Vite
  değişkeni veya kaynak dosyası yapma.
- Örnek: `npm run desktop:candidate -- D:\AURA-test\profiles 15173 18000`.
  Son iki argüman ayrı, boş arayüz portu ve çalışan izole Core portudur.
  Her açılış belirtilen dizinde yeni bir Electron profili oluşturur. Pencere
  kapatılınca aday arayüz sunucusu durur; önceden başlatılmış Core'a dokunulmaz.

Aday, NSIS yükleyicisi veya sürüm onayı değildir. Fiziksel Windows kabulü ve
yükleyici doğrulaması ayrı aşama kayıtlarıdır.
