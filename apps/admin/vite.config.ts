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
                entryFileNames: 'assets/admin-[name]-[hash].js',
                chunkFileNames: 'assets/admin-[name]-[hash].js',
                assetFileNames: 'assets/admin-[name]-[hash][extname]',
            },
        },
    },
})
