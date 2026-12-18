import tailwindcss from 'tailwindcss'
import autoprefixer from 'autoprefixer'
import pageWidthQueries from './pageWidthQueries.js'

export default {
  plugins: [tailwindcss(), autoprefixer(), pageWidthQueries()],
}
