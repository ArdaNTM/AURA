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

### Kameradan nesne tanıma

Normal yerel AURA oturumunda **Görüntü stüdyosu → Kameradan nesne tanıma** bölümünü aç.
**Kamerayı aç → Tek kare al → Bu kareyi yerel modele gönder** sırasını izle. Fotoğraf
seçildiğinde kamera durur; bundan önce Core'a kare yollanmaz. Kareyi silebilir veya
bölümden çıkabilirsin. Bu akış bir görev başlatmaz ve model çıktısı yalnızca tahmin olarak görünür.

Core'un önceden indirilmiş bir Ollama görüntü modeli (`AURA_VISION_MODEL`) gerekir.
Bulut modelleri bu akışa dahil değildir. Yerel kurulumda Ollama'nın bulut özelliğini de
[Ollama'nın yönergesiyle](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)
kapalı tut (`OLLAMA_NO_CLOUD=1`). Kişileri ve özel belgeleri kadraja alma. Uzak Core
ve Oracle web oturumlarında kamera bölümü kasıtlı olarak çalışmaz; bu sürüm buluta kare aktarmaz.
