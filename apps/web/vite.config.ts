import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
    base: '/',
    publicDir: false,
    plugins: [react()],
    build: {
        outDir: 'dist',
        emptyOutDir: true,
        manifest: true,
        rolldownOptions: {
            input: 'index.html',
            output: {
                entryFileNames: 'assets/web-[name]-[hash].js',
                chunkFileNames: 'assets/web-[name]-[hash].js',
                assetFileNames: 'assets/web-[name]-[hash][extname]',
            },
        },
    },
})
