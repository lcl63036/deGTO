import { createApp } from 'vue'
import App from './App.vue'
import './style.css'
import { state } from './store'

createApp(App).mount('#app')

setInterval(() => {
  state.now = Date.now()
}, 300)
