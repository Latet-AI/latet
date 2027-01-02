// A browser notification of something that waits for you, for the Approvals and Company approvals pages.

/** A browser notification, when this tab is in the background and you allowed them; a click brings the tab forward,
 * `open`s what it is about, and closes it. */
export function notifyInBackground(title: string, body: string, tag: string, open: () => void): void {
  if (!document.hidden || typeof Notification === 'undefined' || Notification.permission !== 'granted') return
  const notice = new Notification(title, { body, tag })
  notice.onclick = () => {
    window.focus()
    open()
    notice.close()
  }
}
