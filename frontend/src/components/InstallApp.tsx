import { useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import { useToast } from '../lib/toast'

interface InstallPrompt extends Event {
  prompt(): Promise<{ outcome: 'accepted' | 'dismissed' }>
}

const browser = navigator as Navigator & { install?: () => Promise<unknown> }
const canInstall = typeof browser.install === 'function'

export function InstallApp() {
  const [prompt, setPrompt] = useState<InstallPrompt>()
  const [installed, setInstalled] = useState(() => matchMedia('(display-mode: standalone)').matches)
  const [installing, setInstalling] = useState(false)
  const toast = useToast()

  useEffect(() => {
    function onPrompt(event: Event) {
      event.preventDefault()
      setPrompt(event as InstallPrompt)
    }

    function onInstalled() {
      setPrompt(undefined)
      setInstalled(true)
    }

    window.addEventListener('beforeinstallprompt', onPrompt)
    window.addEventListener('appinstalled', onInstalled)
    return () => {
      window.removeEventListener('beforeinstallprompt', onPrompt)
      window.removeEventListener('appinstalled', onInstalled)
    }
  }, [])

  if (!import.meta.env.PROD || installed) return null
  if (!window.isSecureContext) {
    return <p className="mx-auto mt-3 max-w-md px-4 text-center text-xs text-ink-2">请通过 HTTPS 打开此页面以安装应用。</p>
  }
  if (!canInstall && !prompt && !installing) return null

  async function install() {
    if (installing) return
    setInstalling(true)
    setPrompt(undefined)
    try {
      if (browser.install) {
        await browser.install()
        setInstalled(true)
      } else if (prompt) {
        const { outcome } = await prompt.prompt()
        if (outcome === 'accepted') setInstalled(true)
      }
    } catch {
      toast('无法完成安装。你也可以通过浏览器菜单安装应用。')
    } finally {
      setInstalling(false)
    }
  }

  return (
    <div className="mx-auto mt-3 flex max-w-md justify-center px-4">
      <button
        type="button"
        onClick={install}
        aria-disabled={installing}
        className="inline-flex min-h-11 items-center gap-2 rounded-2xl bg-card px-4 text-sm font-semibold text-accent ring-1 ring-white/[0.06] hover:bg-card-2"
      >
        <Download className="size-4" aria-hidden />
        安装应用
      </button>
    </div>
  )
}
