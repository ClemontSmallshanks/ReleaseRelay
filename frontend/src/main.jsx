import { createRoot } from 'react-dom/client'
import App from './App'
import { ClockProvider } from './components/Timestamp'
import '@fontsource/ibm-plex-mono/latin-400.css'
import '@fontsource/ibm-plex-mono/latin-600.css'
import './index.css'

createRoot(document.getElementById('root')).render(<ClockProvider><App /></ClockProvider>)
