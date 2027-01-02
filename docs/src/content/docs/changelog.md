---
title: Changelog
description: Notable changes to Latet, newest first.
---

Latet follows [semantic versioning](https://semver.org). Changes not in a release yet are listed
under **Unreleased**; each release lists its changes newest first.

## Unreleased

What comes next is on the [roadmap](../roadmap/): a plain refusal from auto mode, MCP tools masked
before Claude Code reads them, a signed installer for Windows, your own name models, more agents,
and the documentation in more languages.

## 0.20.0 (2027-01-02)

Latet 0.20.0 brings what a full review of its code found. Text no longer leaves in clear when the
personal data detector fails or a line carries a `gitleaks:allow` comment; Latet never makes a new
root key over a vault it cannot open, and says what to do instead; settings files are written whole
or not at all, and an undo or a restore cut short puts your files back; commands run with `sudo` no
longer leave root's files in your home folder; and a Latet server gives back the place of every
agent that has ended. When Latet does not start, it now says why.

- **A failure in the personal data detector stops the request.** An error in one of its scans let
  the text through as if it held no personal data: every email address, phone number, IBAN and card
  number in it went out in clear, and the final check let them pass. Latet now stops the request, as
  it already did when any other detector failed.
- **A `gitleaks:allow` comment no longer lets the keys on its line out in clear.** The comment tells
  a scan of a repository to pass over a key committed on purpose, and Latet honoured it too: one
  such comment in a file an agent read, or in a command's output, was enough to send a GitHub, AWS
  or Stripe key on the same line to the provider in clear. Latet now masks those keys like any
  other.
- **Strict data mode masks a text longer than 2,000,000 characters line by line.** A tool's output
  or a JSON value that long is not read for structures, and strict data mode masked nothing in it:
  one large export went out with every name, address and salary in clear. Each of its lines is now
  masked whole, as a file a rule names already was ([production
  data](../concepts/production-data/#the-structures-latet-reads)).
- **A text checked or masked while your settings change is checked and masked again under the new
  ones.** When a change of your settings (a term or a field rule you add, say) took effect while a
  request was being checked, what that check found clean under the old rules was remembered as clean
  under the new ones, and the same text was not checked again: in Claude Code, where the final check
  is what reads each request before it is sent, a value the new rules stop could go out in clear. A
  text masked under the old rules at that moment could also be given again under the new ones, with
  what they mask left in clear. What a check or a masking finds is now kept under the rules it ran
  with. A request prepared again for that reason is no longer refused for what it sends back of the
  provider's own items (thinking signatures or encrypted reasoning, say): its first preparation kept
  its share of the room Latet keeps for its record of such items while the second took its own, and
  with that room nearly full the request was refused and never sent.
- **OpenCode is left as it is when one of its providers already has an address of its own.** A
  `baseURL` for Anthropic, OpenAI or OpenRouter in OpenCode's `opencode.json`, such as your company
  gateway's, was written over with Latet's: OpenCode's requests then went through Latet straight to
  the provider, around the gateway, with the gateway's key. As with Codex and an address Latet
  cannot go in front of, `latet agents apply opencode`, `latet global-install` and `latet upgrade`
  now leave OpenCode as it is and name the address, and OpenCode keeps sending its requests there,
  not through Latet. To route it through Latet, remove that `baseURL`. When OpenCode's file holds a
  mistake that keeps Latet from reading it, one a hand edit left, say, OpenCode is left as it is
  too, and the same commands say to fix the file. Latet also reads OpenCode's file exactly as
  OpenCode does: a comma followed by `]` or `}` inside a text value (`"a, ]b"`) was dropped, and
  that reading decides whether the file is safe to give the launch key of `latet opencode` to.
  Undoing Latet in OpenCode no longer takes away a `baseURL` you set after the apply. If an earlier
  version wrote over your address, `latet agents revert opencode` gives it back when you have not
  edited OpenCode's file since; otherwise put it back by hand ([OpenCode](../agents/opencode/)).
- **An image of the history opens with nothing in it running.** With `history: full`, an image an
  agent had sent that was recorded as an SVG opened as one of the dashboard's own pages: a script in
  it could call the dashboard's API with your session. Such images are now served as what their
  bytes are (PNG, JPEG, WebP or GIF), never as their request declared them, under a policy that lets
  nothing in them run, as an image waiting in the Live Reviewer already was; anything else is
  offered as a file to save.
- **A dashboard request Latet cannot read is refused, never read as empty.** A request whose body
  was not a JSON object, was cut short or was larger than 8 MB was read as an empty one: approving
  all the texts waiting in one project, with a body cut short, approved every text waiting in the
  Live Reviewer, of every project, as an empty request does on purpose. Such a request is now
  refused, and nothing changes.
- **A value Latet finds is never written in a log line or a traceback.** A log line, an error's
  message or a traceback that named one of the values Latet had found or masked could show the value
  itself. It now shows the value's type and its fake, never the value.
- **A request larger than Latet reads is refused for its size, also when masking makes it larger.**
  Over a WebSocket, which Codex signed in with ChatGPT uses, a turn larger than Latet reads (32 MiB
  by default, a server's `max_request_mb`) was refused as a text frame that is not JSON, and one
  that its fakes made larger closed the connection. Over HTTP and over a WebSocket alike, a request
  that the local reviewer's masks or yours in the Live Reviewer made larger ended in a server error,
  or closed the WebSocket. Each is now refused with the size it may not pass, nothing sent, as a
  request that came too large over HTTP already was.
- **A double click on Company approvals no longer decides the next item unread, with Latet
  Enterprise.** When a change of settings or a text of the Live Reviewer left the list once decided,
  the next one moved up under the pointer, and the second click of a double click approved it
  unread; so did a change leaving the list above an opened text, which moved that text's *Approve*
  under the pointer. A decision on **Company approvals**, on a change, a text or a card of *New in
  requests*, now counts only once the whole list, and the text opened, have shown as they are for
  400 ms, as on **Approvals** already.
- **Latet's settings and your agents' settings are written whole or not at all.** A power loss or a
  blue screen right after Latet wrote `config.yaml` or `config.reviewed.json` could leave the file
  empty or filled with zeros: each is now on disk before it takes its name. Codex's `config.toml`,
  OpenCode's `opencode.json` and Claude Code's `settings.json` were written in place when Latet was
  applied, undone or disconnected (`latet disconnect`), and a full disk or a crash could leave one
  cut in half, which neither the agent nor the next undo could read. They are now written whole too,
  each with its permissions, and a link to one, as dotfiles managers make, stays a link. The root
  key in `root.key`, the local reviewer's key and the Claude Code plugin's bridge token are now
  written whole too, and readable by you alone before the key is in them: a crash between creating
  the file and writing it left an empty bridge token, which turned the plugin's bridge off for good,
  and the key sat in a file with the permissions any new file gets until Latet made it private a
  moment later, or for good where the file system refuses that. An empty bridge token is now made
  anew.
- **Latets that start for the first time at the same moment use the same keys.** The daemon at
  login, an agent's wrapper and a plugin can start together, and each made a bridge token and a root
  key of its own (in `root.key` or in the system's keyring). The daemon could then refuse
  `latet stop` and the Claude Code plugin until you restarted it, or seal the vault with a key that
  its next start did not find. Now they all use those of the first, on a network disk that takes no
  locks too. `latet server init` does the same with the master key's file.
- **An apply cut short can be undone.** `latet agents apply` recorded how to undo a file only after
  writing it: stopped by a file it could not write or by a full disk, it left no record, and Latet's
  address could stay in an agent's settings (Codex's `config.toml`, say) for good, read by the next
  apply as your own. The undo of each file is now recorded before the file is written, and Claude
  Code's before its plugin is installed; `latet agents apply` then names the file it could not
  write, in a sentence rather than a traceback, and says that `latet agents revert` undoes what it
  changed.
- **Undoing an agent says what it could not undo, and goes on with the rest.** `latet agents revert`
  and `latet global-uninstall` stopped at the first settings file they could not read, and said `not
  applied` of an agent whose settings still led to Latet with no record of it. They now undo every
  other agent, name the file, say how to finish and exit with 1, and `latet disconnect` gives the
  reason too. And an agent that an upgrade cannot apply again goes on through Latet: some were left
  going straight to their provider.
- **`latet upgrade` waits for the daemon to end before it installs.** It went on as soon as the
  daemon's port closed, while the daemon was still closing its vault and history: on Windows,
  replacing the files of a Latet still running could leave the install half gone. It now waits for
  the daemon's process to end, as `latet restore` already did, and only then copies your vault,
  history and settings; when it does not end, it copies nothing, installs nothing and says to try
  again. An upgrade that stops once it has stopped the daemon, interrupted with Ctrl+C or by an
  error while it copies, starts the daemon again, and says so when it does not come back: the daemon
  could stay stopped with nothing said, and the agents' requests failed until `latet start`.
- **A busy Latet is no longer taken for another program, or for one that is not running.** When Latet
  did not answer for a few seconds, `latet global-install` moved your agents to a second port, where
  a second Latet started on the same data, and `latet upgrade` and `latet restore` replaced files it
  had open. Now each says what stands in the way and changes nothing; and two Latets started at once
  no longer lose track of the one that runs.
- **Latet no longer makes a new root key over a vault it cannot open.** When the system's keyring
  did not answer at start (a locked keychain, or a session without one), or had lost the key (it was
  reset, say), Latet made a new root key over the existing vault, which left the vault and the
  history split across two keys; and a root key kept damaged (in `LATET_ROOT_KEY`, the file
  `LATET_ROOT_KEY_FILE` names, the keyring or `root.key`) was used as it was, or stopped the start
  without saying where it was kept, an empty `root.key` giving an empty key. The daemon now does not
  start, and says where the key is kept and that it is not 32 bytes in base64, or that the keyring
  did not answer or shows no key, and what to do then.
- **What `latet restore` restores with `LATET_KEYRING=off` opens once the keyring is on again.** It is
  what the command says to set where it cannot reach the system's keyring (over SSH, say). With an
  older root key still in the keyring, the next Latet that reached it read that one, and the
  restored values did not open. The key restored in `root.key` is now the one read.
- **A data folder has one root key, however Latet is started.** Where one start reached the system's
  keyring and another did not (your desktop and an SSH session, `LATET_KEYRING=off` in one shell, or
  a keyring that keeps nothing set for another program in `PYTHON_KEYRING_BACKEND`), each could make
  a root key of its own, and what was sealed with one did not open with the other. The first start
  now notes in the data folder where the key is kept, in `root.key.first`. A Latet that cannot read
  it there no longer makes another: it does not start, and says what to do. `latet backup --vault`
  then saves nothing, where it saved the vault with a key that did not open it.
- **`latet restore --abort` puts this machine's files back as they were.** On a machine with no
  `config.yaml`, as after a fresh install, the backup's settings stayed in force after the undo, and
  nothing said so: with the profile `secrets` in them, personal data reached the provider. And where
  a restore was cut off while it moved this machine's vault aside, or its undo was, undoing it could
  delete `latet.db-wal`, the file where SQLite keeps what it has just written, and with it the last
  values found. The settings, the vault, the history and `root.key` now come back as they were.
- **A value you forget no longer comes back from an upgrade copy in use.** When *Forget* met a copy
  `latet upgrade` had taken that another program held, and could not note beside the copies what to
  do to it later (a full disk, say), the copy kept the value, and putting it back with
  `latet upgrade --to` brought the value back; the log could even say it would be done the next
  time. Such a copy is now deleted, or set aside and never offered back where it cannot be deleted,
  and the log says why ([Security](../security/#how-latet-protects-itself)).
- **An unexpected error of the local reviewer counts as a server that does not answer.** An error no
  review expects (a server whose list of models is not a JSON object, or a fault in Latet) ended the
  request with a server error; in the background (`background`), it left the text unanswered and the
  reviewer stopped until the next text came, and a local server whose number of slots is not a
  number stopped the background reviewer at its first text, every later one left unreviewed. Such a
  review now fails as one whose server does not answer: the request follows `on_failure`, the
  background reviewer goes on with the next text, and a number of slots it cannot read counts as
  one.
- **`latet stop` never ends a program other than Latet's daemon.** When what answered on Latet's
  port refused this data folder's token (another folder's Latet, or another program) while
  `daemon.pid` still held an old process number, `latet stop` ended whatever program had that number
  now, by force; and a stop that failed deleted `daemon.pid`, which the next one needed. It now ends
  the daemon's process only once that daemon has agreed to stop and has not exited in time, keeps
  `daemon.pid` while something answers on the port, and, like `latet connect`, says that what
  answers there refused this folder's token and nothing was stopped, instead of saying Latet is
  still running and offering `latet stop`. Another program on Latet's port is no longer taken for
  Latet.
- **Another account's Latet is no longer taken for yours.** On a computer with more than one account,
  `latet start` and `latet status` called Latet running when the Latet on the port was another
  person's, and `latet reload`, `latet stop` and other commands gave it your token. They now say that
  the port is `in use by another account's Latet` and give your token to no other account's program,
  `latet global-install` moves yours to a free port, and `latet stop` says `Latet stopped.` only when
  a Latet stopped ([Troubleshooting](../troubleshooting/#port-5283-is-already-in-use)).
- **With the local reviewer on, a *Forget* no longer holds up the answers of every agent.** The
  local reviewer read and wrote the answers it remembers, kept in the vault, in the daemon's main
  loop: while a *Forget* held the vault, for seconds at times, every answer the daemon was streaming
  waited. It now does so in a worker thread; on a server, its writes to PostgreSQL no longer hold up
  the requests of everyone on the instance.
- **An agent whose settings file has a mistake is shown as such.** When Claude Code's or OpenCode's
  settings file held a mistake (a trailing comma, or an `env` or a provider that is not an object),
  `latet agents status` stopped with a traceback, **Protected agents** could not show the agents,
  and `latet doctor` failed every agent. Such an agent is now *Settings unreadable* in the
  dashboard, which tells you to correct the file and no longer offers `latet agents apply`, which
  could not read it either; `latet agents status` shows it as unreadable, and `latet doctor` says to
  correct its settings file.
- **A mistake in a settings file is said in one sentence, without quoting the file.** When
  `config.yaml`, a rules file or a value given to `latet config set`, `latet config add` or `latet
  server config` was not valid YAML, some commands ended in a traceback, in the bare name of an error
  or in the YAML reader's own words, which quote the line and may show a secret in it. Every command
  now says what is wrong and on which line, and nothing of what is written there.
- **A WebSocket that fails before its provider answers is in the daemon's log.** It was closed as if
  the provider could not be reached, with no line saying why, so a fault in Latet read as the
  provider being down. The log now names the error by its type, as it does for an HTTP request.
- **On a server, one person can no longer take every launch entry.** Each agent a person started
  through Latet (`latet claude`, say) kept its entry after it ended when its exit was not confirmed,
  and one person could fill the server's 4,096 entries: everyone else's launches were then refused.
  Each person now keeps 256 at most.
- **On a server, an open dashboard no longer holds up everyone's requests.** The number of
  dashboards open, which the Live Reviewer reads, and the changes to settings waiting were read from
  Valkey or PostgreSQL in the loop that serves every person's requests, which waited for each round
  trip; they are now read in a worker thread.
- **A server's log says when its database or Valkey fails a launch.** An error of the database or of
  Valkey in a launch's work, or with what a request keeps in Valkey, that Latet did not expect was
  taken as unavailable or absent, with nothing in the log for an operator to follow. The log now
  names each by the error's type, at most once a minute for each. A line about the writes of the
  model's texts that Valkey did not take in time now counts each of the writes dropped together,
  where it counted them as one and told the rest a minute later or never.
- **A server's log says what followed when a step of its work did not finish.** When PostgreSQL or
  Valkey did not answer, the line always ended with "the request was refused", also where no request
  was: a computer that gave its token back was answered, for example, and the end of its person's
  sessions was tried again, at once and then every ten seconds. The line now says that a request was
  refused only where one was.
- **A fake drawn again when Latet starts follows the rules of a new one.** For a value kept as it is
  written in escapes (`Mario%20Rossi`, `Niccol&#242;`) whose fake held it, the fake drawn in its
  place came from the escapes as they are written, not from what they stand for: it was not written
  in the value's escapes, it could still hold the value as it reads, and an address's domain could
  get a fake other than the one it has elsewhere. It is now drawn and checked as a new value's fake
  is.
- **A request no longer undoes a *Forget* made meanwhile, nor the other way round.** When a *Forget*
  and a request of the same conversation changed at once the values Latet remembers you typed in
  clear there, which it leaves in clear from then on, on a computer or on a server, one change could
  wipe out the other: a forgotten value could stay on that list, or the values the request added
  could be lost. Both changes now hold.
- **Start at login works from a folder whose path holds a space, `&`, `<`, `%` or `$`.** On macOS
  and Linux, a Latet installed under such a path (a home folder with a space in its name, say) got a
  login entry the system could not read, or one that ran a broken path, while
  `latet service install` said it was installed: the daemon did not start at login. Run
  `latet service install` again.
- **On macOS, `latet service install` says when launchd did not load Latet's login entry.**
  `latet service install` and `latet global-install` handed the entry to launchd, which starts
  programs at login on macOS, and ignored its answer: `latet service install` said it was installed
  even when launchd had refused it. Both now ask launchd whether it holds the entry. When it does
  not and a desktop session of yours is open, `latet service install` exits with 1 and launchd's
  reason, and `latet global-install` gives the reason and goes on with the rest. With no desktop
  session of yours open, as over SSH, both say that Latet starts at your next login. As root (with
  `sudo`), both refuse before they write anything, as the next change says.
- **Latet's commands no longer run with `sudo` in your home folder.** On macOS, and on Linux with
  `sudo -E`, `sudo` keeps your home folder: what `latet config set`, `latet service install` or
  another command wrote there belonged to root, and your own Latet could no longer change it, or did
  not start at all. Each command now stops before it does anything, exits with 2 and asks you to run
  it as yourself, without `sudo`; `latet claude` and the other wrappers start no agent. Only
  `latet server`, `latet stop`, `latet env`, `latet version` and, for a Latet that root installed
  for the whole computer, `latet upgrade` still run. `latet server` asks for `sudo -H` where it
  would need the connection or a certificate kept in your home folder, and `latet upgrade` says
  first that it takes no copy of your vault, and stops your daemon. Where an earlier `sudo` left a
  file or a folder of root's, the command without `sudo` that meets it names it, with the
  `sudo chown` command that gives it back to you.
- **A daemon that an earlier `sudo` started gives way to your own.** Once its folder is yours again,
  `latet start`, `latet claude` and the other wrappers, and `latet dashboard` stop root's daemon,
  start yours in its place and say so. In between, your agents' requests fail at Latet's address and
  go nowhere else. Where your own could not start, root's goes on protecting your agents, and the
  command says what to do. Where root's still runs beside yours, as when you changed the port in
  between, or holds the port and does not answer, the command gives the `sudo kill` that ends it;
  where Latet cannot tell whether what holds the port is root's, it gives the command that shows
  you. `latet status` says when the daemon is root's.
- **A `latet env` that fails no longer leaves a shell's agents without Latet.** When it could not
  read `config.yaml`, or this computer's connection to a server, it printed no variable, and the
  agents started from a shell whose profile runs it went straight to their provider. It still fails
  and says why, and now prints this computer's own addresses, so those agents reach Latet or
  nothing.
- **`latet global-uninstall` names an agent that still goes through Latet.** When Latet had no
  record of changing an agent's settings, because you merged them by hand or they were written with
  another data folder, it said "not applied" and ended as if all was done. It now names the file
  that still leads to Latet, leaves it as it is and exits with 1.
- **A history record the disk has no room for says that the disk is full.** With the disk full,
  writing an exchange to the history failed with the error "no transaction is active", which hid the
  cause.
- **A request is in the history even when Latet cannot get ready to read its answer.** When an
  unexpected error stopped Latet as it got ready to read an answer (to put your values back in place
  of their fakes, say), the request had reached the provider but was missing from the history, and
  the provider's answer stayed open until Latet next freed its memory. The answer is now closed at
  once, and the request shows in the history with the provider's status, the flag *Error* and no
  answer, since none reached your agent.
- **`NaN`, `Infinity` and `-Infinity` in a request to Latet's own API are refused.** They are not
  JSON, but the dashboard's API, the calls of the agents' plugins, the applications API, the
  tutorial and a server's administration read them as numbers, and a limit compared with one of them
  limits nothing. Each of these calls now answers 400, and so does a number too large to hold, such
  as `1e999`, as Latet Enterprise's calls already did. What an agent sends to its model is read as
  before.
- **A notice about a term that cannot be masked never repeats the term.** When a project's
  `latet.yaml` or its settings held a term without a letter or a digit, the notice on the project's
  page quoted it, and a term is a value of yours. It now says which entry it is ("entry 2 left
  out"), as the notices about terms that are too long and about patterns already did. An import says
  it in the same words. A mistake in the YAML of a `latet.yaml` or of an imported file is now said
  by its line and column, never by its text: a term written without quotes that starts with `!` was
  quoted whole.
- **When an internal error keeps a launch key from being opened, the terminal says so.** The agent
  started without the key, and the terminal said that Latet had not answered in time, which was not
  the cause. A line now names the type of the error, never its words, which could hold a folder or a
  token, and the sentence after it no longer gives a cause it does not know. A step of the tutorial
  that could not run now shows the type of the error too, in place of its words.
- **What you search in the Vault stays out of the page's address.** The dashboard wrote the search,
  often a real value, in the address, and the browser kept it in its history. The address now holds
  only the type, the class and the page. A link saved earlier that holds a search opens the Vault
  without it and drops it from the address, but opening it records it once more in your browser's
  history; the entries already there stay until you delete them. Reloading the page, or opening it
  in a new tab, starts without the search.
- **What you search in the Vault is in no address the dashboard asks for either.** The page sent the
  search to Latet in the address of its request. The address of a request is what a proxy writes in
  its access log, so a company's proxy in front of a Latet server could keep the real values people
  searched for. The dashboard now sends the search in the body of the request. The entries already
  in such a log stay until you delete them; reload a dashboard left open during the upgrade.
- **On a server, a launch left halfway gives its place back.** When Valkey's reply was lost while
  Latet opened or renewed an agent's launch, or the instance stopped midway, the launch kept its
  place for good: one of the person's 64 and one of the server's 1,024. Only the instance that had
  started the step could free it, and one that had stopped never did. Now any instance ends such a
  launch about six minutes later and frees its place. A reply that arrives after that changes
  nothing: a launch that has ended never comes back.
- **On a server, an ended launch is forgotten after a day, as on a computer.** When an agent's exit
  was never confirmed (its terminal was closed, for example), its launch left an entry on the server
  for good, one of the 4,096 it can hold (256 for each person, from this version). Any instance now
  removes the entry a day after the launch ended, or as soon as the exit is confirmed. The next start
  of the agent opens a launch of its own, with a new key ([launch
  keys](../concepts/projects/#launch-keys)).
- **On a server, an agent that ends by itself leaves no entry behind.** The command that started the
  agent says that it ended while the server is still closing its launch, and the server refused to
  take it, so each ordinary end left an entry there for good. The server now waits two seconds at
  most for the launch to close, then removes its entry.
- **On a server, a launch key Latet does not know is refused.** A request with a launch key the
  server did not know (of another server, or of a launch it had forgotten) was decided as claimed:
  when it named no folder, it left without its project's own terms, even from a project where Latet
  is off. A server keeps its open launches in its database, so a key it does not know is the key of
  none of them. The request is now refused, as it is when the launch has just ended, and the agent
  is told to close and to be started again from a new terminal. A request without a launch key, and
  a computer's own Latet, work as before ([launch keys](../concepts/projects/#launch-keys)).
- **One agent that cannot be set up no longer stops `latet global-install`.** The command ended with
  a traceback, its settings already saved, the other agents not set up and the daemon not started.
  Now it goes on, finishes its other steps, lists at the end each agent that failed with the reason
  and the command that tries again, and ends with exit code 1. It also says that, until it is
  applied, such an agent may go to its provider without Latet. A `settings.json` of Claude Code that
  is not valid JSON is named, and nothing is changed for it. `latet agents apply` goes on in the
  same way.
- **`latet global-install` no longer moves the port because of a daemon of root's.** When a Latet
  started by an earlier `sudo` held the port and did not answer for a moment, it was taken for
  another program, and your agents were moved to another port. The command now stops with nothing
  changed, and names the command that ends that daemon.
- **What answers on Latet's port in its place no longer breaks a command.** When another program
  listened there and sent something Latet does not send, a few commands ended with a traceback, or
  read its answer for as long as it went on. Every answer is now read up to a limit, and one that is
  not Latet's counts as no answer.
- **When Latet refuses to start, it says why.** `latet start`, `latet claude` and the other commands
  that start it said only that it stopped while starting, and `latet doctor` said to run `latet
  start`. They now give the reason Latet itself gave, such as a root key that cannot be read, with
  what to do about it, and `latet doctor` says when that was.
- **`latet doctor` describes what Latet does now.** What it listed under "Stops in 0.11" has titles
  of its own: projects with Latet off, calls Latet does not support, agents that carry no launch
  key. It now counts, by destination, the requests in your history that were refused for a call Latet
  does not support: it looked for paths that the history does not keep, and so found none. An image
  no one reads is reported once, under *Text in images*. The daemon no longer looks for these at its
  first start.
- **A service that still runs `latet serve --passthrough` starts again.** Since 0.11 it ended at
  once with a message. It now starts as without the option, with every request masked, and says that
  the option does nothing: take it out.
- **On macOS, the folder of a server's administration token, and of a key written with `--out`, is
  checked like every other private folder.** One of yours must be closed to other users (`chmod
  700`), and no entry of its access list may let another account in. A folder of root's that only
  root can write is still accepted.
- **A *Forget* wins over what the local reviewer is reading.** Latet keeps what the local reviewer
  answered, so as not to read the same text twice, and learns what it finds in the background. An
  answer that came just as you forgot a value it held could bring the value back into the vault. The
  value is now left out. On a server, such an answer can still be kept if its text is being read
  elsewhere at that moment, and the encrypted answers already kept for a person are not searched:
  each goes once its text has not been sent for 90 days. The time an answer was last used is written
  once a day at most, no longer at each reading.
- **Every request Latet refuses once it has read it is in the history**, over HTTP and over a
  WebSocket. Some refusals left no trace there: a request to an address Latet does not send to, one
  that arrived while the settings could not be read, one of a conversation that could not be read,
  and several refusals over a WebSocket. Each now has its row, which says why it was refused and
  holds nothing of its text. The address a request was refused for is never in it. A request over
  HTTP whose conversation cannot be read is now refused with Latet's reason and error 503, no longer
  with a bare error 500.
- **A *Forget* says when a copy of the vault may still hold the value.** `latet upgrade` keeps copies
  of the vault, and a *Forget* cleans them too. When a copy was in use, or could be neither cleaned
  nor deleted, only the log said so. The Vault page now shows a notice, and the
  [security page](../security/#how-latet-protects-itself) says what you can do.
- **Approve all waiting approves only the requests its question counted.** In the Live Reviewer, a
  request that arrived before you confirmed was approved with the others, even with the question
  already open. The requests approved are now those waiting when you press the button, as many as
  the question says. One that arrives later stays waiting for you. A program that calls the
  dashboard's API without naming the requests approves every one waiting, as before.

## 0.19.7 (2026-12-29)

Latet 0.19.7 fixes a re-apply that undid Claude Code for an address Latet refuses, a change applied
although Latet could not record it as approved, VPC endpoints of other services refused as Bedrock,
a Codex whose version cannot be read taken for a recent one, and the daemon and a server's instance
slow to stop while agents are connected. The agents' notes, where their requests go and the health
checks on Protected agents are now in the dashboard's language.

- **A re-apply no longer undoes Claude Code for an address Latet refuses.** Where you had changed
  the address in Claude Code's `settings.json` by hand since Latet wrote its own,
  `latet agents apply claude` and `latet upgrade` checked the address Latet had replaced, not
  yours. With one Latet refuses (plain `http` to a server on the internet), they uninstalled the
  plugin, then said that Claude Code was left as it was, while its requests went straight to that
  address. They now refuse before undoing anything, and an address of yours that Latet accepts is
  no longer refused because of the one it replaced.
- **A change Latet cannot record as approved no longer applies.** When `config.reviewed.json`
  could not be written (held by another program, such as an antivirus or OneDrive), Latet only
  said so in its log and weighed the next change against the older record: undoing what you had
  just approved applied without asking, and so did a `config.yaml` put back while Latet was off.
  Latet now writes the record first and tries again for about two seconds; when the file stays
  held, nothing applies, the dashboard and the command say why, and a change you approve keeps
  waiting for you.
- **Only a VPC endpoint of an Amazon Bedrock service is refused as Bedrock.** With your AWS login,
  an `ANTHROPIC_BEDROCK_BASE_URL` on any VPC endpoint (`….vpce.amazonaws.com`) was refused as
  Amazon Bedrock through a VPC endpoint, and Latet did not start Claude Code, also for PrivateLink
  to your company's gateway or a private API Gateway endpoint. Now only the endpoints of Bedrock's
  services are refused (its runtime, `vpce-….bedrock-runtime.<region>.vpce.amazonaws.com`, and the
  others such as `bedrock-agent-runtime`, zonal and FIPS ones included); an endpoint of another
  service is a destination like any company address ([company
  endpoints](../agents/company-endpoints/#where-latet-cannot-go-in-front)).
- **A Codex whose version cannot be read is no longer taken for a recent one.** When
  `codex --version` failed or did not answer in time, Latet treated Codex as 0.115 or later. On an
  older Codex, `latet codex` then gave the address only in an option such a Codex ignores, so its
  requests went round Latet, and `latet agents apply codex` wrote into `config.toml` an address it
  never reads. `latet codex` now also hands it the address in `OPENAI_BASE_URL`, the only one an
  older Codex reads, and does not start it with a provider of its own; `latet agents apply codex`
  and `latet global-install` leave it as it is, and they and `latet doctor` say to check that
  `codex --version` works ([Codex](../agents/codex/)).
- **The daemon stops at once while an agent or a dashboard is connected.** With an agent started
  through Latet (such as `latet claude`) running, a dashboard open, or Claude Code waiting for your
  decision in the Live Reviewer, stopping the daemon (`latet stop`, for one) waited three seconds
  for these connections, which stay open as long as they last, then cut them and wrote two errors
  into its log, one with a traceback ("Exception in ASGI application"). They now end as soon as the
  daemon takes no new connection, the wait for your decision answered as still pending: the daemon
  stops at once and logs no error, and agents and dashboards connect again to the daemon that
  starts next, as before. An answer from a model still under way is given three seconds to finish,
  as before, and one that takes longer is still cut with those two errors.
- **A Latet server's instance stops at once while agents or dashboards are connected.** Stopping an
  instance (to replace it in an upgrade, for one) waited its 30 seconds for the dashboards' streams
  and for the connections that agents started through Latet keep open, then cut them, with errors
  and tracebacks in its log. An agent cut that way had its launch key ended on every instance, so
  each of its requests was refused until it was started again, and `latet claude` lost the AWS
  session it had handed over. These connections, and Claude Code's wait for your decision in the
  Live Reviewer, now end as soon as the instance takes no new connection, and their clients connect
  again through the load balancer to another instance, which takes over the agent's launch key and
  its AWS session, held there again by `latet claude` so that it still ends with it. A text you
  approve just as the instance stops now reaches Claude Code through the next instance; it could be
  lost before, and Claude Code withheld it. An answer from a model still under way is given 30
  seconds to finish, as before ([Server
  operations](../concepts/server-operations/#upgrading-and-adding-instances)).
- **The agents' notes, where their requests go and the health checks on Protected agents are in
  the dashboard's language.** The notes beside each agent (an older Codex, Codex Desktop or
  OpenCode Desktop found, an address on this computer that Latet leaves alone, and the others),
  where each agent's requests go or why Latet cannot go in front of it, and the health checks
  above the table were in English whatever language the dashboard was set to. They are now in its
  language, the commands they name as they are and still offered to copy, each once; the command
  that updates an older Codex and the one that adds an address on this computer as a destination
  are now offered to copy too. `latet doctor` and `latet agents status` say them in English, as
  before.

## 0.19.6 (2026-12-27)

Latet 0.19.6 fixes an import refused whole: a field rule that would lower protection is now left out
with what would lower it, and the rest of the import is added.

- **An import is no longer refused whole for one field rule.** An import leaves out what would lower
  protection and adds the rest. A field rule that could take a field from a secret or `EMAIL` rule,
  and so lower protection, was weighed only together with the rest of the import: the whole import
  was refused, and with it the rules that only add protection. In the dashboard, which weighs an
  import in the repositories Latet has seen with a `latet.yaml` of their own, that was a field rule
  that could take a field there from the file's secret or `EMAIL` rule (a `contact` of another type
  beside the file's `contact` typed `EMAIL`); with `latet rules import --project`, one that could
  take a field from one of your global rules (`x.contact` beside your `contact` typed `EMAIL`). Such
  a rule is now left out with what would lower protection, `--all` or *Apply these too* applies it
  as well, and the rest is added. An import whose additions lower protection only together, or with
  too many additions to find those that lower it alone, is still refused ([export and
  import](../concepts/export-import/)).

## 0.19.5 (2026-12-25)

Latet 0.19.5 brings two fixes on the domains of addresses. Where a stricter rule takes a field typed
`EMAIL`, the address's domain no longer goes out in clear elsewhere in the text, and every address
of a list in such a field now brings its domain along. More forms of an address bring their domain
along too: in a link's query, with a local part in quotes, in a script with combining marks and in
JSON written inside a longer text.

- **An address's domain no longer goes out in clear where a stricter rule takes a field typed
  `EMAIL`, nor from a list of addresses.** A field typed `EMAIL` brings its address's domain along:
  the domain is masked wherever else it appears. In a project, of your first rule for a field and
  the first of the repository's `latet.yaml`, the stricter applies; where one of them typed the
  field `EMAIL` and the other, stricter (redacted, or a secret), applied in its place, the address
  was masked as that rule says, and its domain went out in clear elsewhere in the text, such as in a
  note beside it. With Latet Enterprise, so did a stricter rule of a `latet.yaml` over a company
  field typed `EMAIL`. And of a list of addresses in a field typed `EMAIL`, split by commas, by `/`
  or by lines, only the last address's domain was masked; with `EMAIL` left out of `pii`, not even
  that of an address after a name (`Ops desk <ops@acme.example>`). The domain of every address of a
  field typed `EMAIL` is now masked too, in the same text and in later ones, whatever else the value
  holds. Where a stricter rule takes such a field, yours or the `latet.yaml`'s, the addresses it
  finds there bring their domains along all the same, whatever names the two rules have (`contact`,
  `user.contact`, `cont*`, `*email*`), and that rule keeps its type; so do those of a field your
  company types `EMAIL` (Latet Enterprise), whichever rule takes it. A rule with a star or a broader
  name (`contact` over `user.contact`) may name other fields too, which no rule types `EMAIL`: there
  an address it finds brings its domain along where its last label is one a registry hands out or a
  company gives its own hosts (`.corp`, or `.mycorp` where the address is the whole value) ([field
  rules](../concepts/production-data/#field-rules)).
- **More forms of an address bring its domain along.** Every address of a field typed `EMAIL` brings
  its domain along, whether the rule that types it is yours, the `latet.yaml`'s or your company's
  (Latet Enterprise, [locked rules](../enterprise/locked-rules/)), and whichever rule takes the
  field. They now do so in a link's query (`?to=ops@acme.example`), with a local part in quotes, in
  a domain in a script with combining marks (Devanagari, Thai) and in JSON written inside a longer
  text with its escapes as they are (`\n`). In the other fields a rule with a star or a broader name
  may name, an address also brings its domain along where the address is the whole value and its
  domain's last label is one a company gave its own hosts (`acme.mycorp`). Unless a rule types the
  field `EMAIL`, a version (`node@20.11.1`), a branch (`origin@main`) or a file such as
  `logo@retina.svg` or `getty@tty1.service` still brings nothing.

## 0.19.4 (2026-12-24)

Latet 0.19.4 brings two fixes. A new fake of an amount with decimals never ends in only zeros after
the point, so a model can no longer write it as a whole number that gives the tool the value. With
Latet Enterprise, an address a field rule of yours finds in a company field typed `EMAIL` brings its
domain along, masked wherever else it appears.

- **A new fake of an amount never ends in only zeros after the point.** Latet gives a number with
  decimals a fake with as many decimals, drawn at random, so about 1 amount in 100 got a fake such
  as `7613.00` for `4500.00`, or `8,866.00` for `1,382.00`, and 1 in 10 of those with one decimal
  (`7695.0` for `4500.0`). A model that wrote such a fake in a tool call without its zeros (`7613`)
  gave the tool `4500`, a whole number of 4 digits that is masked only in the conversation that was
  shown it, and an amount with decimals of its own, such as `4500.05`, left the tool the fake. A new
  fake now always has a decimal other than 0; a fake Latet already gave a value stays as it is
  ([numbers in a tool call](../concepts/restoring-answers/#numbers-in-a-tool-call)).
- **A field rule of yours no longer leaves a company address's domain in clear, with Latet
  Enterprise.** Under the company's [locked rules](../enterprise/locked-rules/), a field the company
  types `EMAIL` brings its address's domain along: the domain is masked wherever else it appears.
  Where a field rule of yours had the name of that field, such as `contact` typed `MYTYPE`, or could
  name it first, such as `cont*`, the address was masked as your type and its domain went out in
  clear elsewhere in the text, such as in a note beside it. An address your rule finds there now
  brings its domain along too, in this text and in later ones, in both exception modes; your rule
  keeps its type, and its values are masked as your settings say.

## 0.19.3 (2026-12-24)

Latet 0.19.3 brings two fixes. With Latet Enterprise, a field rule of yours with the name of a
company field no longer leaves the field's values in clear through a type of its own that your
policies let through. A request that only names its folder no longer takes your settings for it that
undo what the repository's `latet.yaml` adds.

- **A field rule of yours with the name of a company field no longer leaves it in clear by its type,
  with Latet Enterprise.** Under the company's [locked rules](../enterprise/locked-rules/) with
  `exceptions: personal`, the default, a field rule of yours with the name of one of the company's
  is merged with it, and the field is masked. Where your rule gave the field a type of its own, such
  as `ledger_code` typed `MYTYPE`, and your policies, a project's, or a recognizer of yours let
  `MYTYPE` through, the field's values went out in clear, those of a field the company keeps secret
  included. Your type is now masked at least as strictly as the company's field, as it already was
  for a rule of yours that may name the field first, such as `customer.*`: a term or a recognizer of
  yours of that type no longer leaves what it finds in clear either. With `exceptions: company`
  nothing changes: the field was already masked.
- **A folder that only a request names no longer takes your settings that undo its repository's
  `latet.yaml`.** A request that only names its folder, by the header `x-latet-project` or by the
  working folder Codex, OpenCode and Gemini CLI write into their requests, gets the
  [project's](../concepts/projects/) rules that add protection, never its loosenings. Your settings
  for a folder that undid what its `latet.yaml` adds, such as `profile: balanced` where the file
  sets `profile: max`, lowered nothing against your global rules, and were not taken for a
  loosening: such a request got them, and a private IP address the file's profile masks went out in
  clear. They are now weighed against your global rules with the file's, and such a request gets the
  file's rules. Nothing went out in clear that your global rules alone mask, and an agent bound to
  the folder, by the plugin or started by Latet in it, still gets your settings whole.

## 0.19.2 (2026-12-22)

Latet 0.19.2 brings fixes set aside while 0.19.0 and 0.19.1 were made. Under strict data mode, a
number with thousands of decimals in what an agent reads no longer holds Latet up for seconds. A
change of your field rules or policies that lowered the protection a repository's `latet.yaml`
gives, by moving your rules in a repository that redacts their type or by putting the file's rule
for secrets or addresses out of use, applied without asking: it now waits for your approval. A
change of your field rules made with a command, as an agent makes it, is now weighed in every
repository Latet remembers, not only in those a conversation reached since the daemon started.
Adding field rules above a long list, or sorting it, no longer waits for approval where it masks no
field less, while a change that moves many rules past many others still waits for it without being
weighed. On a server, each mark of a value given back is now written once instead of twice; the
tables stay the same, and the instances are replaced one at a time ([Server
operations](../concepts/server-operations/#upgrading-and-adding-instances)).

- **A number with thousands of decimals no longer holds Latet up.** Under strict data mode, a number
  with thousands of decimals in what an agent reads, such as a page, a file or a tool's answer, held
  Latet for seconds and took hundreds of MB while it got ready to check the conversation's answers
  for fakes left in them. A number of 16,000 decimals took 7.1 s and 500 MB, and now takes about
  20 ms and less than 1 MB. With a number of 3,000 decimals in the conversation, a part of an answer
  full of numbers took up to 25 times as long to check, and now takes about as long as without it; a
  checked unmask of the applications API with that number in the unmask's `shown` took 230 ms, and
  now takes about 8 ms. The answers are checked as before, and the same places are reported. No
  value went out in clear because of it: only the time and the memory change.
- **A change that moves your field rules in a repository that redacts their type waits for
  approval.** In a repository whose `latet.yaml` sets a type to `redact` and has a field rule of its
  own, a field follows the stricter of your rule and the file's, yours when they are as strict. A
  change that moved one of your rules of that type under another of yours with a less strict
  policy, such as `*` above your rule `iban` of type `IBAN` where the file sets `IBAN` to `redact`
  and has its own rule `iban`, turned `[REDACTED:IBAN]` into a fake in that repository, and applied
  without asking: your rules were weighed as one list with the file's, whose rule of the same name
  hid yours. Your rules are now weighed apart from the file's, and such a change waits for your
  approval, with the reason `field rules: changed or removed` for that project. No value went out
  in clear: the value stayed masked, as a fake instead of `[REDACTED:IBAN]`. Where a rule of the
  file keeps the field as strict, the change waits for approval all the same, although it lowers
  nothing there. The file's own rules are weighed apart from yours too: where your settings for
  that project set `IBAN` to `allow`, which sets aside the file's rule `iban` of type `IBAN` so that
  its rule `*` that makes values secrets applies, a change that no longer set `IBAN` to `allow` made
  the value a plain fake instead of a secret, and applied without asking where you had a rule `*` of
  your own. It now waits for approval too.
- **Adding field rules above a long list, or sorting it, no longer waits for approval when it masks
  no field less.** Since 0.19.0 a change that puts field rules in a new order is weighed pair by
  pair: each rule placed above another that may name the same field. Up to 0.19.1 each rule placed
  above another counted as a pair, whether the two could name the same field or not, and past
  20,000 pairs the change waited for your approval without being weighed: adding 41 rules above a
  list of 500, or 11 above a list of 2,000, sorting 500 rules by name, or turning around a list of
  more than 200 rules that mask, waited for approval as `field rules: changed or removed` although
  it masked no field less. Only the rules that may name the same field count now, and such a change
  applies at once, also a list of up to about 450 rules turned around. A rule added above them that
  masks a field less, such as `*` with `mask: false`, still waits for approval. A change that moves
  many rules past many others, such as a list of 2,000 rules that mask, sorted by name, or of about
  450 or more turned around, still waits for approval without being weighed. A list of rules kept in
  clear (`mask: false`) turned around applies as before up to about 6,300 rules; a longer one now
  waits for approval at once, where it applied after up to more than a second of weighing (1.2 s for
  60,000 rules, about 25 ms now).
- **A server writes each mark of a value given back once.** On a server, writing the marks of an
  answer's 200 new values given back in PostgreSQL takes about 25 ms, about 6 ms less than before on
  the same computer (31 ms): each mark was written and then written again with the count the other
  instances read it by, and is now written once, with that count. The other instances read the
  marks as before.
- **A change of your field rules or policies that puts a repository's rule for secrets or addresses
  out of use waits for approval.** In a repository whose `latet.yaml` has field rules of its own, a
  field follows the stricter of your rule and the file's, yours when they are as strict. A rule of
  yours as strict or stricter took the field from the file's rule, and the change applied without
  asking, also where the file's rule makes values secrets and yours does not, or is of type `EMAIL`
  and yours of another type. Where the file types `customer.*` as `EMAIL` and you add `*notes` of
  type `CUSTOMER`, both masked, the field `customer.notes` followed your rule: its value stayed
  masked, as a fake of another type, but the domain of an address in it, which a rule of type
  `EMAIL` also masks wherever else it appears, was left in clear elsewhere in the text under the
  `secrets` profile, which finds no addresses of its own. The same went for a rule of yours that
  kept `*.email` in clear made a secret, which then outranked the file's rule `email` of type
  `EMAIL`, and for one of your policies made stricter so that a rule of the file outranked one of
  yours that makes values secrets. Such a change now waits for your approval, with the reason
  `field rules: changed or removed` for that project. Where Latet cannot tell whether the two rules
  apply to one field, as with two names with a star, the change waits for approval all the same, as
  does one that moves very many of your rules past such rules of the file.
- **A change of your field rules made by a command is weighed in every repository Latet remembers.**
  A change of your field rules alone, made with `latet config` or `latet reload`, the commands an
  agent uses, was weighed only in the repositories a conversation had reached since the daemon
  started, not in the other repositories with a `latet.yaml` of their own that Latet remembers.
  Where it lowered protection only in one of those, it applied without asking, and that repository
  followed it once a conversation reached it. So went a change that moves your field rules in a
  repository that redacts their type, or that puts a repository's rule for secrets or addresses out
  of use (both above), and, since 0.19.0, a rule of yours left with no type, such as `acct` of type
  `IBAN` in a repository whose `latet.yaml` sets `IBAN` to `redact`, where the value became a fake
  instead of `[REDACTED:IBAN]`. Such a change is now weighed in every repository Latet remembers,
  and waits for your approval as it does when you save it in the dashboard; a start that finds it in
  `config.yaml` weighs it there too. While one of those repositories cannot be read, `latet reload`
  changes nothing and says so, as it does for a change of your policies.
- **Upgrading.** On a server the tables stay the same: replace the instances one at a time. While an
  instance of 0.19.0 or 0.19.1 still runs beside one of this release, the two may mark the same
  value given back at the same moment, and PostgreSQL then ends one of the two writes after about a
  second (its `deadlock_timeout`). Where it ends this release's, the mark is tried once more and the
  answer goes back about a second late; where it ends the older instance's, that instance refuses
  its answer (503). Once every instance runs this release, this no longer happens.

## 0.19.1 (2026-12-21)

Latet 0.19.1 speeds up the reading that 0.19.0 added, in which Latet looks in each request for the
values it gave back. The same bytes leave as in 0.19.0: each request is masked, and each answer
restored, exactly as before. A server's tables stay the same ([Server
operations](../concepts/server-operations/#upgrading-and-adding-instances)).

- **What is faster.** Measured on one computer against 0.19.0, beside 100,000 values given back, at
  the median of three runs. With strict data mode on, the last step of masking reads a tool's result
  of 1.1 MB with 24,000 numbers in 37.5 ms, where 0.19.0 took 45.8; a history of 1,400 tool calls
  takes 6 to 9% less time to mask the first time (10.0 s against 11.0), and 9 to 13% less when it is
  sent again with two more turns (1.37 s against 1.57). Marking the 200 values of an answer on a
  computer, in a vault that marked 100,000 already, takes 5.4 ms, where it took 6.6. With strict
  data mode off, the tool's result of 1.1 MB (sent once or again, in a conversation shown no value
  strict data mode masks) and an answer streamed back take about 2% less time than with 0.19.0, and
  the history sent again about as long.
- **What is slower than 0.19.0.** On a server, writing the marks of an answer's 200 values in
  PostgreSQL takes about 33 ms, where 0.19.0 took 30 on the same computer: Latet's code for that
  write is the same as in 0.19.0, no cause was found, and it stays under the 50 ms Latet allows for
  it. On a server, once a conversation was shown a value strict data mode masks, Latet now writes
  this to Valkey again with each text that shows the conversation entries new to it, so that every
  instance still knows it where Valkey lost the conversation meanwhile. For a conversation that
  holds 8,000 entries in Valkey, the most Valkey keeps of one conversation, this costs about 0.7 ms
  more for each such text than with 0.19.0. And two figures read 1 to 4% slower than with 0.19.0,
  within this computer's noise: with strict data mode off, a history of 1,400 tool calls masked the
  first time, and a tool's result of 1.1 MB sent again once the conversation was shown a value
  strict data mode masks.
- **What is still slower than 0.18.2,** which does not look for the values given back. With strict
  data mode off, in a conversation shown no value strict data mode masks, a request takes 1.05 to
  1.20 times as long as with 0.18.2, where Latet aims at 1.05 at most: the history of 1,400 tool
  calls 1.06 times the first time and 1.14 times sent again, the tool's result of 1.1 MB just over
  1.05 times, and 1.20 times sent again. An answer streamed back by the gateway takes 1.10 times as
  long, where Latet aims at 1.05. With strict data mode on, the history takes 1.125 times as long
  the first time, where Latet aims at 1.1. In Claude Code, the plugin restores an answer in the time
  it took with 0.18.2.
- **More memory on a computer.** The vault's SQLite database now keeps up to 32 MiB of its pages in
  memory, where it kept SQLite's default of about 2 MB, so that marking an answer's values finds in
  memory the pages it writes. A daemon holds one connection to its vault, so it may take up to
  32 MiB more memory. A daemon also keeps a record of up to 60,000 texts in which the last step of
  masking wrote no fake, with the marked values it found in them, so that such a text need not be
  read whole again once its conversation was shown more values: by Latet's own weighing this record
  takes up to about 46 MB, and 120 bytes more for each marked value found. A server's vaults are in
  PostgreSQL and do not change. The readings of 100,000 marked values still take about 18 MB.
- **What Latet reads ahead takes 64 MiB at most.** On a computer, while the model answers, Latet
  reads the texts that the conversation's next request will send again. Those waiting to be read so
  now take 64 MiB of memory at most: past that, the oldest are read when their requests come. A text
  of more than 1 MiB is always read when its request comes, since read ahead it would hold up the
  masking of other requests. Either way the request leaves with the same bytes.
- **A text written against many marked values no longer holds up masking for seconds.** Where a
  vault marked many values of [the rest](../concepts/production-data/#once-a-value-is-given-back)
  (words, dates, short codes) that begin with the same word, a text of 2 MB written to match them
  kept Latet's masking busy for 2.6 to 23 s with 0.19.0, and other requests waited behind it. Such a
  text now takes under a second.

## 0.19.0 (2026-12-19)

Latet 0.19.0 gives a tool the real number where the model wrote a fake as a number in a tool call,
and keeps a value it gave back from leaving in clear when it comes back in another text. On a server
the tables change: read **Upgrading** at the end of this list before you upgrade one.

- **A value given back stays masked where it comes back.** Strict data mode masks a value in its
  table, JSON document or `key=value` pairs, and Latet puts the real value back when the model
  writes its fake in an answer or a tool call. Up to 0.18.2 Latet knew such a value again only in
  the exact text it had restored: it left in clear with a later request whenever it came back
  otherwise, as in the model's answer with a line the agent added, an argument with a space added,
  the same history after the daemon restarted, an answer stopped and then continued, a compaction's
  summary, a sub-agent's prompt, a system prompt or a memory file, a file the agent wrote and read
  again, or a tool repeating it in prose; on a server, also an answer not sent back within the hour.
  Latet now marks each value it gives back, before the answer that holds it reaches the agent, and
  looks for the marked values as the last step of masking each request, in a project that uses
  strict data mode, field rules, or files and web addresses that count as data, and in a
  conversation that was shown one of their values: a code or a phrase (`AFT-8659-3438`,
  `HIV positive, refused the treatment`) wherever it comes back, in files and web results too; an
  amount where the model writes it, and where a tool repeats it in a conversation that was shown it;
  a whole number of 4 digits, a word or a date where the model writes it in such a conversation. The
  same holds for the values of a field rule that masks, and of files and web addresses that count as
  data. Phone numbers and card numbers put back as digits alone are looked for in every project.
  What still leaves in clear: any other value given back, in a project without strict data mode,
  field rules, or files and web addresses that count as data, in a conversation that was shown none
  of their values; an amount you type, and the same amount after it; an amount or a whole number in
  a file read in another conversation; a word or a date a tool repeats; a value a tool changed, such
  as a total; and the other cases listed in [what stays in
  clear](../concepts/production-data/#what-stays-in-clear). See [Once a value is given
  back](../concepts/production-data/#once-a-value-is-given-back).
- **The real number in a tool call.** A fake the model writes as a JSON number in a tool call comes
  back as the value, so the tool gets `4500.0` where the model wrote `2145.1`. Since 0.18.0 such a
  number stayed the fake and was reported. It comes back when it is written plainly with the fake's
  sign, has 4 digits or more, keeps its value in a program that reads numbers as doubles, and needs
  no more decimals than the model wrote; any other stays the fake and is reported, as a number cut
  (`2145`), one of 3 digits, or a card number of 19 digits. On every protocol, streamed or whole,
  through the gateway, and in Claude Code with the plugin; not where Gemini's API is asked for the
  arguments streamed in pieces, nor for the agents an API key's token serves; there a phone number
  or a card number that a tool repeats as digits alone stays as the tool wrote it. An amount of
  strict data mode written with other separators in a tool call's string now comes back at any turn
  of the conversation, not only at the turn that showed it. See [Numbers in a tool
  call](../concepts/restoring-answers/#numbers-in-a-tool-call).
- **Claude Code: the plugin puts numbers back too.** Claude Code 2.1.350 was seen to keep a tool call
  as the model wrote it and to send that back, never the number the tool got: live, with `--resume`
  and `--continue`, in a compaction's request, in a sub-agent and in the transcript. So the plugin's
  hook writes the numbers the daemon puts back in the tool's input, and checks at each turn that
  every copy of such a call still holds the model's number: one that holds another stops the request,
  with words that say to start a new conversation with `/clear`, and the hook puts no number back
  for the rest of that session. Latet checks the newest Claude Code this way every day. The plugin
  puts numbers back only with a daemon of 0.19.0 or later, and a Claude Code session left open
  through the upgrade keeps the plugin it started with: start it again. A tool call whose input
  holds, as a JSON number, 16 digits that read as a card number now stops the request, in Claude
  Desktop's Code tab too; in a string, such digits pass as before. What the hook cannot see,
  and what the daily check does not run, are listed under [In Claude
  Code](../concepts/restoring-answers/#numbers-in-a-tool-call).
- **A request the plugin stops says why in the conversation.** When the Claude Code plugin stops a
  request (a route around Latet, a copy of a tool call that holds another number, a value in clear,
  a conversation from before Latet, a Latet server that failed or refused, a daemon that did not
  answer), its words are now also the turn's text: `claude -p` prints them, and
  `--output-format json` puts them in `result`, where such a run printed nothing before. The run
  still exits with `0`, so a script tells a stopped request by its words. The conversation keeps the
  words as the turn's answer, and a later request sends them with the history: they name no value.
- **A text already sent counts as sent to its provider alone.** A text of yours or of a tool that a
  conversation already sent leaves as it left, so that the provider's cache holds. What Latet kept of
  it named no provider: a session moved from a local model to a cloud one sent the cloud provider, in
  clear, a value Latet learnt since, of any kind that is no secret. The record now names the provider:
  through the gateway, such a text is masked anew for another one, and in Claude Code a conversation
  resumed with another base URL stops until `/clear`, as its messages say. Amazon Bedrock and Google
  Vertex count as one provider each, whatever the region, the account or the project.
- **A number's new fake never reads as one people write by themselves.** A number of strict data
  mode or of a field rule gets a fake that, read as a number, is never a multiple of 100, a power of
  2, a year from 1900 to 2100 or a well-known port (`2000`, `8080.0`): a model's own `"limit": 2000`
  or `"port": 8080` is then never taken for a fake and given a value. Of the 9,000 whole numbers of 4
  digits, 8,591 are left as fakes. Fakes drawn before stay as they are.
- **What Latet keeps of the model's answers.** Latet remembers the model's texts it restored, so that
  the model gets back what it wrote, and now with them the values restored in each, which a new
  conversation that sends such a text is shown, so that its fakes still come back; and, by a keyed
  hash, each line of 16 characters or more that held a value given back. On a server these last a
  week after their last use (the model's texts lasted an hour in 0.18), within 32 MiB each for an
  identity ([sizing Valkey](../concepts/server-operations/#sizing-valkey)).
- **Forget takes the value's mark too**, with the records of the model's texts and lines that named
  it: nothing of the value is kept. A conversation that goes on may send it again, so start a new
  one ([Vault](../dashboard/#vault)). For the agents an API key's token serves, an answer of the
  model that named the value is then read as a new text ([what it
  removes](../applications/forget/#what-it-removes)).
- **The applications API marks nothing.** An application holds both texts: send the model back the
  masked texts and its own answers, never the unmasked ones ([masked twice, unmasked
  twice](../applications/#masked-twice-unmasked-twice)). The agents an API key's token serves through
  the gateway work as in 0.18: nothing given back to them is marked, and no number is put back in
  their tool calls.
- **What it costs.** Latet reads each text it sends once more, for the values it gave back. Measured
  against 0.18.1, beside 100,000 values given back: with strict data mode on, that reading takes
  about 48 ms on a tool's result of 1.1 MB with 24,000 numbers, and a history of 1,400 tool calls
  takes 1.27 times as long to mask the first time (13.4 s against 10.6); with strict data mode off,
  the history takes 1.08 to 1.17 times as long the first time, and the result 1.04 to 1.17. On a
  computer, a conversation's next request, which Latet reads while the model answers the last one,
  takes 1.03 to 1.04 times as long, and about 30 ms more for a result of 1.1 MB once the
  conversation was shown a value strict data mode masks. A resumed conversation of 200 tool calls,
  beside 3,000 values given back, takes 1.12 to 1.16 times as long on its first request (1.20 to
  1.33 once the conversation was shown a value strict data mode masks), and an answer streamed back
  about 1.15 times, for the numbers of its tool calls. Marking the 200 values of an answer takes
  about 4 ms on a computer (7 ms in a vault that marked 100,000 already) and 34 ms on a server with
  PostgreSQL; the readings of 100,000 marked values take about 18 MB of memory. A tool's JSON output
  that strict data mode or a field rule masks now leaves as the tool wrote it, with its spaces and
  line breaks, rather than compact, so that it leaves the same before and after Latet gives a value
  back, and the provider's cache holds: an indented output of 1.64 MB leaves at 1.65 MB, where
  written compact it left at 1.03 MB, about 60% more tokens.
- **Upgrading.** Start a new conversation where Latet gave back values of strict data mode before
  the upgrade: they have no mark, and a conversation that goes on may send them in clear. Start
  Claude Code again too: a session left open keeps the plugin it started with, which marks nothing
  that the text of an answer shows you on the screen. On a computer the vault only gains a table,
  and `latet upgrade --to` goes back to 0.18 as before: a value forgotten there loses its mark
  too. On a server the tables change (migration
  022): take a copy of the database with `pg_dump`, stop every instance, run `latet server migrate`
  once with 0.19.0 and start them all with it; a server goes back to 0.18 only from that copy. What
  0.18 kept of the texts a conversation sent names no provider and is read as nothing sent: through
  the gateway such a text is masked anew, and in Claude Code through the server's gateway a
  conversation whose history holds a value Latet learnt after the text was sent stops once, until
  `/clear`. See [Server operations](../concepts/server-operations/#upgrading-and-adding-instances).
- **A conversation stopped for its history.** The words Claude Code shows, and the dashboard's,
  now name a conversation resumed with another base URL among the causes.
- **A change that puts field rules in a new order waits for approval when it masks a field less.**
  Latet masks a field by the first of your field rules whose name matches it, the field's whole name
  or its last part: with `customer.*` above `notes`, the field `customer.notes` follows
  `customer.*`. Up to 0.18.2 a change was weighed against the first rule of each name alone, so a
  rule moved above another that names the same field applied at once, even where that field's
  values then left in clear (a type whose policy is `allow`, or `mask: false`), were no longer
  masked as a secret, or were masked under a less strict policy. A rule added above the other
  applied at once too where it no longer masked them as a secret, or masked them under a less
  strict policy (one that left them in clear already waited for approval). Such a change now waits
  for your approval, as `field rules: changed or removed`, like any other change that lowers
  protection.
- **A field rule that only becomes a secret no longer waits for approval.** Up to 0.18.2 a change
  that makes a secret of a field rule whose type's policy is `allow`, and changes nothing else in
  it, was taken to leave more in clear, and waited for approval. With Latet Enterprise the company's
  floor makes such a rule a secret where it may name one of the company's secret fields. Of what
  your policies mask, the rule leaves nothing more in clear, and the change now applies at once.

## 0.18.2 (2026-12-17)

Latet 0.18.2 corrects two ways in which a value could reach the provider in clear. A server's tables
stay the same ([Server operations](../concepts/server-operations/#upgrading-and-adding-instances)).

- **A value after a key a field rule names is read however it is written.** A `key=value` pair was
  read only in a run of two or more on a line, and the final check read pairs the same way: a tool's
  output holding only `pin=580274`, under a rule that makes `pin` secret, went out in clear. A key
  that one of your field rules names, secret or masked, is now read alone too, and in the other ways a
  value is written after a key, such as `pin = 580274`, `--pin 580274`, `pin: 580274` at the start of
  a line, `os.environ["PIN"] = "580274"`, `<pin>580274</pin>` or JSON written inside a string; the
  final check reads the same forms. A text of more than 2,000,000 characters is searched for these
  keys too. Under a secret rule, code that uses the field's name can be read as its value, as
  `string;` in the line `password: string;`: the page says how to avoid it. See [Field
  rules](../concepts/production-data/#field-rules). Reported by
  [@FusionOfFleshAndBone](https://github.com/FusionOfFleshAndBone).
- **Claude Code: the summary of a compaction is masked.** Since Claude Code 2.1.350, the summary a
  compaction leaves ends with the path of the session's transcript, which holds your user name on the
  computer. The plugin let that summary through as it was, as the model's own text: the daemon's final
  check then stopped the turn after `/compact` (in an interactive session, every later turn until
  `/clear`), and a second compaction, which sends the history in a request of its own, sent the user
  name to the provider in clear. The plugin now masks the summary as it masks the rest of a request,
  and withholds it when the daemon cannot mask it.

## 0.18.1 (2026-12-14)

Latet 0.18.1 makes Codex 0.174 and later work again, and corrects what 0.18.0 added: the check of an
answer for fakes left in it, and what a company approval keeps. A server's tables stay the same
([Server operations](../concepts/server-operations/#upgrading-and-adding-instances)).

- **Codex 0.174 and later work through Latet again.** Latet refused every question Codex sent to a
  model since 0.174.0, the version of 2026-12-04, for two headers it did not know: `x-codex-exclude`
  and `x-codex-exclude-stream-fields`, by which Codex asks the provider to leave some fields out of
  its answer. Latet now takes both off, and counts them in the dashboard as it does the other headers
  it takes off, so that the provider sends the whole answer, the one Latet reads and checks.
- **An item of an answer that has no ID is checked as the others are.** On the Responses API, the
  one Codex speaks, a provider gives an ID to each item of its answer, a message or a tool call.
  Some OpenAI-compatible providers give none, or an empty one, and Latet could not tell two such
  items apart: after one sent in pieces, one sent whole went out unchecked, and so did a message
  given only at the end of the answer. A place there where a fake may be left was not reported, and
  under `leftovers: hold` a tool call with such a place reached the agent, and only then did the
  answer fail. What could be left was a fake, a wrong value, never a real one. Latet now tells these
  items apart by their place in the answer and by what they say. Under `hold`, in a conversation
  that holds a fake, an item of a streamed answer with neither an ID nor a place (`output_index`)
  stops the answer, as one Latet cannot check: with a provider that gives neither, every such answer
  stops, and the rule to choose is `report`. The arguments a tool call gives whole at its end are
  now checked too where they differ from those sent in pieces, with an ID or without: before, they
  went out unchecked. See [Hold a tool call](../concepts/restoring-answers/#hold-a-tool-call).
- **Codex over a WebSocket: turns that fail or are held.** A turn that failed in the middle of a
  tool call's arguments passed as clean, though Latet could not check them, cut short: under
  `leftovers: report`, the default, it is now reported `not-checked`. None of those arguments had
  reached the agent, since Latet holds them until they are whole. The next turn on the same
  connection could then be stopped at its end, for the call the failed turn had left open: nothing
  of a failed turn is carried into the next one any more. A turn that `leftovers: hold` stopped at
  its last event counted as two exchanges in a server's metrics (`latet_agent_exchanges_total`); it
  now counts as one.
- **The dashboard names both reasons why an answer could not be checked yet.** The card of an answer
  stopped for that named only an upgrade, while a server still makes its vault's keys. It now also
  names a vault's database that does not answer, and says when trying again helps.
- **What an approval keeps no longer tells how many people met the part, with Latet Enterprise.**
  Since 0.18.0 a company approval keeps, sealed, what its decision weighed, and the length of what
  was sealed told whoever can read the database roughly how many people had met the new part. All of
  them now take one size, 256 KiB: about 134 MiB for 512 approvals, the most a company has in force
  at once (one that ended or was revoked keeps its space for 30 more days). An approval made by
  0.18.0 works as before, and takes that size when the security team next renews it. An instance of
  0.18.0 cannot renew an approval that 0.18.1 made or renewed (`not-renewable`): start every
  instance with 0.18.1. Renewing an approval removed since the list was read now says that it is no
  longer there (404), not that it cannot be renewed (409). See [Central
  approvals](../enterprise/approvals/#new-in-requests).
- **On a server, a small conversation with numbers of strict data mode waits for nobody.** After its
  values changed, its answers waited behind the long answers of other people. They are now checked at
  once, as those of any other small conversation are.

## 0.18.0 (2026-12-12)

Latet 0.18.0 puts back the fakes a model rewrote, on every path, and reports where one may be left.
An application written for 0.17 (an n8n node of version 1, `latet-client` 0.1.0) gets the unmask of
0.17, the fakes as they were given and nothing more, until its key checks every unmask
(`latet server keys check-every-unmask`) or it moves to a client that asks for the check.

- **Fakes a model rewrote come back, or are reported.** A model that was given fakes does not always
  write them as it got them: it regroups an IBAN, drops a phone number's country code, calls a person
  by the first name alone. Latet put a fake back only where the answer held it as it was given, so
  the others stayed in the answer, where a customer or a file could get them: a wrong value, never a
  leak, as the real one never reached the model. Latet now puts such a fake back where that is safe,
  in the layout the model chose, in an agent's conversation (through the gateway and the Claude Code
  plugin) and in a checked unmask of the applications API, and reports each place where a fake may
  still be left, by one reason (`ambiguous`, `name-part`, `digits`, `number`, `accents`,
  `translated` or `not-checked`), never by the text there. A first name or a surname alone, an
  initial with the surname, and the codes and amounts of strict data mode come back too, where the
  conversation, or the unmask's `shown`, holds that fake. What is not detected: a paraphrase, a
  nickname, a number in words, a name in another alphabet, a city named in another language outside
  a table of three towns, and a number the model computed from fakes. See
  [Restoring answers](../concepts/restoring-answers/), which has the table of each case on each path.
- **The applications API: a checked unmask, asked for or set for a key.** An unmask is checked when
  it sends `"check": true` or `shown` (the masked text the model was given for each text), or when
  its key checks every unmask; any other is restored exactly as 0.17 restored it, at the same speed,
  and answers its text and `restored` alone. A checked unmask answers `unrestored` (the places where
  a fake may be left), `restored_parts` (each place where a part of a person's name came back alone)
  and, with `shown`, `shown_mismatch` (a text that holds a whole fake its entry does not, the one way a
  wrong entry shows: each entry must be the masked text of its own text, or an answer that names a
  customer by the first name alone can get another customer's first name back). Without `shown`, most
  IBANs and card numbers come back from another layout, a phone number, a VAT number or an ID never,
  and a name only whole. A checked unmask takes longer: with a key of 200,000 values, 1,278 log lines
  a second against 2,775 for one that is not checked, and a call of 100 replies with their prompts as
  `shown` in 362 ms. A call of 1,000 ordinary replies is checked whole, sent alone or with their
  prompts; past what one call looks up, the texts that remain are `not-checked`, never those read
  before. `latet server keys check-every-unmask KEY on` checks every unmask of a key with no change to
  the application, which still reads only the text and `restored`; `keys list` marks such a key, and
  `key.updated` records the change. The administration log's `apps.unmasked` adds, for a checked
  unmask, the texts sent with `shown`, the values restored from another layout (`loose`), the parts of
  names restored alone, the places listed, the texts `not-checked` and those with `shown_mismatch`.
  See [A model's answer](../applications/#a-models-answer).
- **Agents: reported, and held if you choose.** In an agent's conversation, a place where a fake may
  be left gives the exchange the flag *Fake may be left*, by which **Live** filters, and the exchange
  marks each place in the answer with its reason; Latet Enterprise's SIEM gets the places counted by
  reason (`leftovers`) and a `leftover` event for a tool input of the Claude Code plugin. The rules are
  sized for what agents write: the last digits of a fake are reported from six, or from four for a
  card number, an IBAN or a phone number of the same request after a mask (`**** 4821`) or words such
  as `ending in`, in the five languages. An answer Latet could not read, in a conversation that holds
  a fake, is reported `not-checked`, never passed as clean. The new rule `leftovers: hold` (the
  default is `report`) also stops, before it runs, a tool call with a place or whose check could not
  run, and an answer, or the rest of one, that Latet could not read: Claude Code with the plugin denies
  the call with Latet's words, and the model reads them; Codex shows the turn failed and does not try
  again; the other protocols end the answer with an error that carries the words. Calls of the same
  answer that ended before the held one have reached the agent already. Prose is never held. It is set
  in the dashboard's **Rules** page or in `config.yaml`, for a project (a repository's `latet.yaml`
  may only hold), in a rules file, and with Latet Enterprise in a company policy that locks it. See
  [Hold a tool call](../concepts/restoring-answers/#hold-a-tool-call).
- **A number in a tool call's JSON stays the fake, and is reported.** A fake the model wrote as a
  JSON number in a tool call's arguments came back as its value through the gateway, which then sent
  that value back to the provider in clear with the next request, as Latet knows a tool call that
  comes back by its strings alone. Such a number now stays the fake and is reported (held under
  `hold`), on the gateway and in a Claude Code tool input, where the plugin passed it to the tool
  unchecked. A tool that takes amounts or phone numbers as JSON numbers gets the fake; an amount of
  strict data mode still comes back by its value inside a string.
- **An ordinary word is no longer restored as a name.** A part of a person's fake came back wherever
  it stood as a word: with `Marco Rossi` masked as `Luca Gentile`, a reply opening `Gentile cliente`
  came back `Rossi cliente`, and in a conversation `the Green button` could take a real surname. A
  part that is an ordinary word of the five languages now comes back only inside the whole fake;
  alone it stays as written, reported `name-part` where that person is in scope.
- **A first name two people share stays as the fake.** Where two people an agent's conversation was
  shown have fakes that share a part of the name (two fakes named Marco), that part, used alone in
  the model's answer, came back as one of the two, whichever came first. It now stays as the model
  wrote it, and is reported `ambiguous`; each full name still comes back.
- **The domain of a fake address, written alone, comes back in a conversation.** An agent's
  conversation shown `marco.rossi@acme.it` left the domain of its fake, written alone
  (`see margie-6e5a.example`), as the fake, with nothing said, where the applications API put back
  `acme.it`. It now comes back, through the gateway and in the plugin; where a server's store cannot
  say yet which domain an address taught the vault, that conversation's answers are reported
  `not-checked` until it can.
- **Larger lists of fake names.** A person's fake is drawn from 753 Italian first names and 8,135
  Italian surnames (from Wikidata), and 10,000 English first names and 10,000 surnames (from the US
  Social Security Administration and the 2010 US Census), where a vault of many people drew the same
  few names again. A name that is a frequent word, a month or a weekday of the five languages, a
  common technical word, or a noun or an adjective of the five languages is left out, so no part of a
  new fake is an ordinary word. The fakes a vault holds stay. The sources are credited in
  `THIRD_PARTY_NOTICES.md`.
- **The tutorial's people have plain names**, the same at every run and at every Start over (Laura
  Bennett, `laura.bennett@...`).
- **`latet-client` 0.2.0 and the n8n nodes 1.1.0.** `latet.unmask(texts, shown=...)` asks the server
  to check every text, sends the masked texts (`shown` always named), and `UnmaskResult` gains
  `unrestored`, a list of `Unrestored(type, entity_class, start, end, reason)` (`None` from a server
  before 0.18.0, which checks nothing), `restored_parts` and `shown_mismatch`. `unmask_runnable`
  takes `{"text": answer, "shown": prompt}`, the prompt a string, a prompt template's value or a
  message, and with `result=True` gives the whole `UnmaskResult` ([RAG](../applications/rag/)). A
  mapping or a set given as the texts is refused (`TypeError`), as their order is not the results';
  `forget` still takes a set, or a mapping's keys, as 0.1.0 did. The n8n nodes add node version 2, which every new node gets: Unmask asks for the
  check, takes a Masked Text and sends an item that may hold a fake to a second output, Needs Review,
  or marks it, or stops the workflow (If a Fake May Be Left); it refuses a Masked Text that reads
  another item (`.first()`, `.last()`, any `.all(` of another node) unless One Masked Text for All Items is on, sends items of
  different texts that share one Masked Text to Needs Review (`sharedMaskedText`), counts the parts of
  names restored alone (`restoredParts`, and A Name Used Alone to review them), and sends 100 items a
  call unless Batch Size is set. An Unmask of node version 2 needs Latet 0.18.0 or later; nodes of
  version 1 work as before, but for the fix of Continue On Fail, which gives an item that failed as
  `error` alone in every operation ([n8n](../applications/n8n/), which also says where the fakes are
  kept).
- **A server: the tables change.** Migration 020 adds a table for the vaults' loose keys, the keyed
  hashes of the letters and digits of a fake and of its value, of a phone number's national number
  and of the words of persons' fakes, each with its print
  ([what the server stores](../concepts/server/#what-the-server-stores)), and builds as it runs an
  index of each vault's entries by type: about 5 s for 2 million entries, 10 to 25 s for 10 million,
  1 to 2 minutes on slow disks. Migration 021 adds each API key's setting `check_every_unmask`, off.
  Migration 704 adds a column where each company approval keeps, sealed and apart from the
  approval, what its decision weighed: a renewal reads it, a read of the approvals never does. Every
  server applies it, with or without a license. Take a copy of the database with `pg_dump`, stop every instance, run `latet server migrate` once
  with 0.18.0 and start them all with it
  ([Server operations](../concepts/server-operations/#upgrading-and-adding-instances)): an instance
  of an earlier release writes no loose keys for the values it keeps, and retires none for the fakes
  it forgets or gives anew. After the start, each vault's loose keys are made once, in the background;
  until a key's are made, every text its unmask checks is answered `not-checked`; and until a vault's
  are made, every answer in an agent's conversation of that space that holds a fake of a phone
  number, an IBAN, a card, a VAT number or an ID is reported `not-checked`, and stopped under
  `leftovers: hold`. An instance makes them one vault at a time, a waiting person's before a waiting API key's (one
  under way ends first): set a
  locked `hold` once the first are made, or expect such stops meanwhile. The loose keys'
  prints count in an index's 16,777,216 prints (a phone number up to four, an IBAN or a card number
  two, a person two or three); a vault whose words fit and whose loose keys do not keeps an index of
  its words, and looks its loose keys up in PostgreSQL. A database that ran migration 020 from a
  build of the repository made before this release must be made again: that migration changed. A fake
  retired before 0.18.0 (its value forgotten, or the fake given anew) has no loose keys, so a fake
  drawn later may share its letters and digits. Written as it was, the old fake is never restored;
  regrouped, in an old text, it could come back as the newer fake's value. That takes an IBAN or a
  card number of 12 drawn characters or more whose newer fake shares them, a chance near one in
  10<sup>12</sup>, or a newer fake that the call's `shown` holds: this is the risk that remains.
- **What it costs an agent.** Restoring a streamed answer takes as long as in 0.17 (1.01 times, a
  conversation of 1,000 values, 300 of them phone numbers, IBANs, card numbers and IDs). Slower: the
  first time a conversation's fakes of those kinds are judged, about 15 ms for 300 new ones, about 6 ms
  of it reading each phone number once in each process; when the vault changed between a request and
  its answer, the restores are made again, so that answer's stream takes 1.1 times as long, the
  plugin's restore 1.45 times, and the request's step that makes them about 30 ms more at 1,000 values.
  A conversation of 1,000 values keeps about 3.9 MB of restores in memory, at most 16 conversations' of
  them outside a server. Checking each answer for places where a fake may be left, which runs by
  default, adds about 2.4 ms for each 10 KB of it: with the check, a streamed answer takes 1.26 times
  as long as in 0.17, and the plugin's restore 2.25 times.
- **The security team renews the company's approvals, with Latet Enterprise.** An approval of
  something new lasts 90 days, and nobody could renew one: on its last day each busy part stopped
  everyone at once until a new card was decided. *Renew*, on *Approved by your security team*, now
  grants one in use anew for 90 days from then, as an approval is granted: by someone of the
  security role, while central approvals are on, under the requesters' rule. A renewal is weighed
  under that rule twice, and must pass both: on what the approval kept of its decision (who had met
  the part, and who controlled each API key among them then), and as things stand now. An approval
  made by 0.17.0 or earlier kept none of it, nor did one whose part about a thousand people or more
  met: nobody renews it (`not-renewable`), and once it ends, the next request that carries it opens
  a new card. The list marks each approval that ends within 7 days and says how many do. A renewal
  is in the administration log as `approval.new_part`, with the decision `renew`. A person's renewal
  of their own approval of something new is now refused when the approval was revoked meanwhile, as
  the security team's is: it extended the revoked approval before. See [Central
  approvals](../enterprise/approvals/#new-in-requests).
- **Keys nobody controls count together as one person, with Latet Enterprise.** Under central
  approvals, someone of the security team who met a new part approves it for everyone only when two
  other people met it too. The administration could make API keys that nobody controls and hand out
  their tokens: someone of the security team holding the tokens of two such keys counted as three
  people, and approved alone what they had sent. API keys that nobody controls now and nobody
  controlled when they met the part, and people deleted since, now count together as one other
  person, however many of them met it. See [Who may
  decide](../enterprise/approvals/#who-may-decide).
- **A card nobody decides ends after 30 days.** A card of something new waited until someone decided
  it or a newer one pushed it out: an undecided company card kept its requester's text, and one of
  the company's 512 places, long after the last request that carried it, and on a computer `latet
  doctor` kept warning about it. A card now ends by itself 30 days after it opened, whether it is a
  person's, an API key's or the company's, and approves nothing: the next request that carries what
  it held opens a new card, one of the hour's 12. A card older than that ends at the upgrade. A
  card's 30 days, a refused part's and those of the record of who met each new part are counted in
  elapsed time, so that none ends an hour early or late when the clocks change. See [Approving what
  is new](../getting-started/upgrading-to-0-11/#approving-what-is-new).
- **12 new cards an hour on all of a server's instances together.** A person or an API key opens at
  most 12 new cards an hour, but each instance of a server counted its own: cards refused on one
  instance, a restart or a space closed while idle let someone open 12 more in the same hour. The
  count is now one for the whole server, kept in Valkey under a keyed hash that names nobody. When
  Valkey does not answer within half a second, each instance counts on its own for the next 30
  seconds, as the limits on sign-in attempts do.
- **A disabled API key's approval is revoked without enabling the key.** `latet server new-parts
  revoke` refused the approval of a disabled key until the key was enabled again, and from that
  moment the approval let its requests through until it was revoked. It now revokes it while the key
  stays disabled. Disabling a key still leaves its approvals as they are. See [Server
  administration](../reference/server-administration/#new-parts-of-an-api-key).
- **A group SCIM pushes is named by its ID, with Latet Enterprise.** A SCIM token names its groups
  as it likes, a person's e-mail or name included. One that had moved Alice's e-mail away could name
  a group of its own after it, and `latet server roles grant alice.rossi@acme.com admin` then gave
  the role to that group. `latet server roles` and `latet server controllers` now take a group SCIM
  pushed by its ID alone (`latet server groups list` shows it), and refuse its name; a group made by
  hand or for the sign-in settings is still named by its name. A name shaped like a person's ID
  (`u_…`) names that person alone, and no group may take one: SCIM's change is refused, and so is
  the next save of sign-in settings that map a provider's group to such a group. Every `latet`
  before 0.18.0 finds such a group by its name on the administrator's computer, where the server
  cannot refuse it: update `latet` on the computers administrators use it from. See [Sign-in, groups
  and roles](../enterprise/sign-in/#the-first-administrator).
- **The daily check of new agent versions opens issues.** The check that runs the newest Claude Code
  and Codex through Latet each day failed alike on anything new, and only the e-mail of a failed run
  told anyone. It now sorts what it finds in three: what stops a person (a refusal, an agent that
  crashed or hung, and, on a released version, something new that waits for an approval), what the
  check could not see, and news on a version not released yet; the first two fail the run, news does
  not. Besides each request's body, it reads its method, path, query and headers, as the gateway
  does. A second job, which runs none of the agents' code, opens a GitHub issue labelled
  `agent-drift` for each agent family that breaks, comments on it when that changes and closes it
  once the family works again, and one for news, each new name told once; new issues are assigned to
  the login the repository variable `AGENT_DRIFT_ASSIGNEE` names.
- **Releases are built with no cache.** The release and the documentation site restore no cache, and
  every action of the release and of the daily check runs by its commit, so that nothing the daily
  check runs can reach what a release builds.

## 0.17.0 (2026-12-06)

- **Who met a new part is remembered for 30 days, with Latet Enterprise.** Under central approvals,
  someone of the security team who met a new part approves it for everyone only when two other
  people met it too. Latet counted a part's requesters from what it kept of the part: someone whose
  card had been refused or dropped as their oldest, or whose request was refused before a card
  opened, was not counted, so someone of the security team could approve alone what they had sent.
  Latet Enterprise now keeps a record of who met each new part, which the rule reads, for 30 days
  after the last of their requests that Latet held back for it or let through by an approval for
  them alone, whatever became of their card. The record keeps no value and no field's name, only
  keyed hashes of them, and nobody sees it. For an API key it also keeps who controlled the key
  then: they still count as having met the part through it after they stop controlling it or the key
  is deleted, and a key nobody controls any more counts among the others as them. Someone whose
  requests meet more than 1,024 different new parts in 30 days counts, for each one past that, as
  having met every value of its field, and past 1,024 fields too as having met every part, until 30
  days after the last of those requests: their record closes, and the administration log says so
  (`approval.new_part.met_full`). A field or a closed record only finds the decider among a part's
  requesters: it never makes anyone one of the two others for a part they did not meet. The
  administration reopens a record that closed or reached a bound with
  `latet server approvals reopen PERSON_OR_KEY`, and each reopen is in the administration log
  (`approval.new_part.met_reopened`): a closed record ends within 25 hours, and both bounds count
  anew the parts and fields met since the reopen, old ones met again included, while what was met
  before still counts until it lapses. A server's tables change, with or without a license: take a
  copy of the database with `pg_dump`, stop every instance, run `latet server migrate` once with
  0.17.0 and start them all with it
  ([Server operations](../concepts/server-operations/#upgrading-and-adding-instances)). See
  [Central approvals](../enterprise/approvals/#who-may-decide).

## 0.16.1 (2026-12-03)

- **Claude Code and Codex behind a gateway that serves another provider's model.** A gateway such as
  free-claude-code, which serves an agent the model of an OpenAI-compatible provider (NVIDIA NIM,
  Mistral, a server running vLLM or llama.cpp), hands on the ID that provider gave each tool call.
  Latet knew these IDs (`chatcmpl-tool-…`, `functions.Bash:0`, Mistral's nine letters and digits,
  llama.cpp's 32) on Chat Completions alone: once the model had called a tool, every later request of
  the session was refused (`request body refused (correlation identifier)`), and no request exception
  could let it through. They now pass on the protocols Claude Code and Codex speak too, and Kimi K2's
  on Gemini CLI's protocol too, read and checked as before. So does the gateway's own ID (`tool_` and
  a UUID), which it gives a call when the provider gives none, or one already used: it waited for an
  approval under `ask` and was refused under `refuse`.

## 0.16.0 (2026-12-02)

Latet 0.16.0 holds a request that carries something Latet does not know yet until you approve it in
the dashboard, and the upgrade moves every installation to this new default: read **Upgrading to
0.16.0**, the first of this list, before you upgrade.

- **Upgrading to 0.16.0.**
  - **New members and values wait for your approval: every installation on `check` moves to
    `ask`.** The new default, `unknown_members: ask`, holds a request that carries something Latet
    does not know yet until you approve it. The upgrade moves every settings record on `check` to
    `ask`, on a computer and on a server, without an approval, since a `check` you chose and the
    default of 0.15 look the same; one on `refuse` keeps it. The first time an agent sends something
    new (a new value such as an effort, an ID of a new form, a new model, a field no request profile
    names, Claude Code's new text fields included), its request waits, the agent says that nothing
    was sent and where to look, and its card waits on **Approvals**. To have new members and values
    pass once checked, as in 0.15, set `unknown_members: check`, in `config.yaml` or under *New
    request members* on the **Rules** page: a change that lowers protection, which waits for your
    approval. A `config.yaml` written outside Latet (a template, a file a container mounts) that
    sets `check` also sets `settings_revision: 1`, or Latet moves it to `ask` as it starts.
    `latet doctor` says it once after the upgrade.
  - **A server: the tables change.** 0.16.0 adds the tables of cards and approvals: take a copy of
    the database with `pg_dump`, stop every instance, run `latet server migrate` once with 0.16.0
    and start them all with it
    ([Server operations](../concepts/server-operations/#upgrading-and-adding-instances)).
    `latet server status` tells each instance of an earlier release, which cannot read `ask`, to be
    stopped and started with 0.16.0. The first start writes one `setting.defaulted` entry to the
    administration log, with the value `ask`. Each person decides the cards of their own requests in
    their dashboard; an API key's go to the people who control it, or to the administration
    (`latet server new-parts`).
  - **With Latet Enterprise and central approvals, the cards go to the security team,** values
    included: the security team sees what requests carried, a new model's name say, under the
    safeguards of the Live Reviewer's texts. Tell people first: each person is told in their
    dashboard ([Central approvals](../enterprise/approvals/#new-in-requests)).
  - **`refuse` now refuses Claude Code's new text fields.** Under `unknown_members: refuse`, a text
    field no request profile names on a request Latet only checks (Claude Code, Bedrock, Vertex),
    which passed once checked in 0.15, is refused, so that `refuse` lets through nothing that `ask`
    stops. A company on `refuse` loses Claude Code at its next new text field until a release of
    Latet names it: set `ask` to approve such fields instead.
  - **Going back** from 0.16.0 to an earlier release: first set `unknown_members` to `check` or
    `refuse`, and a project's `ask` to `refuse`. An earlier release cannot read `ask`: it does not
    start on one in `config.yaml`, and leaves out one in a repository's `latet.yaml`. A server goes
    back by restoring the copy of its database taken before the upgrade, which holds its settings as
    they were then.
- **What a new version of an agent sends, approved in the dashboard.** A new version of an agent
  stopped working behind Latet each time it sent a value, an ID's form or a model Latet's lists did
  not hold, until a release of Latet named it: four times in three weeks. Now Latet reads it as it
  reads a member no request profile names, with every detector, and under `ask` the request waits: a
  card on **Approvals**, under *New in requests*, shows each new thing, its place in the request and
  what was sent (a value of lowercase words as it is, an ID by its form, anything else by its kind
  and length), with how many people and requests met it. *Approve* lets exactly that through, on
  that destination and request profile, over HTTP and in a Codex turn over a WebSocket, for 90 days
  at most, read and checked on every request; *Refuse* refuses it for 30 days. **Protected agents**
  lists the approvals, with *Revoke* and *Renew*, and an exchange that passed with one says *a new
  value you approved*. A value a detector finds is never approvable. A card is decided only in the
  dashboard, and an API key's, while it waits for the administration, also with `latet server
  new-parts`, which refuses to run inside an agent; never by an agent's launch key, and the agent's
  words name no command. What stays closed in every mode still needs a release: the type of an item
  and the role of a message, the values that change how data is handled, stored resources, new model
  families and the models of an account, and so does an ID or a cache key whose form Latet cannot
  name, such as a cache key Codex makes of a new word, a colon and a UUID, or a new dated form like
  Hermes Agent's session IDs. Under `check` a new value passes once checked, save a new model, which
  waits. The dashboard records these requests as `body-new-parts-waiting`, `body-new-part-refused`
  and `body-new-parts-limit`, and those refused under `refuse` as `body-new-value`, `body-new-id`,
  `body-new-cache-key`, `body-new-model` and `envelope-new-model`. Where no card can be opened, the
  agent's words say why and what helps: an hour's wait past 12 new cards, decisions while too many
  wait, or a request of more than 64 new things split into smaller ones. `latet doctor` and `latet
  server status` say how many cards wait. See [New members and
  values](../getting-started/upgrading-to-0-11/#new-members-and-values).
- **Any text at a new field, approved once.** Beside a new field whose value is a text, a card
  offers *Approve any text here*, so that a field whose short value changes with each request
  (`"ab12cd34"`, `"turn-12"`) is approved once, not value by value up to the 12 new cards of an
  hour: any text at that place passes from then on, for that destination and request profile, as
  under an exception typed `string` written by hand, and every detector still reads each value on
  every request. It is offered on a person's card, an API key's (`latet server new-parts approve
  --any-text`) and a company card alike, never for a new value of a field Latet knows, an ID, a
  cache key or a model. The approval keeps no value, is listed as *Any text*, and its entry in the
  administration log says `any_text`. A word no detector recognizes then leaves from that field
  without anyone having seen it, as [Security](../security/) says.
- **One approval for everyone, with Latet Enterprise.** On a server with central approvals, the
  security team decides the cards of every person and API key, and one approval lets them all
  through, for that destination and request profile. A person of the team approves something they
  met themselves only once two other people met it too. The list shows kinds, places and counts; a
  card's values open only for the security role, in a session of the company's sign-in, written
  first to the administration log, once an hour at most for each decider and card. A person can
  refuse a company approval for themselves; only the security team revokes it for everyone. See
  [Central approvals](../enterprise/approvals/#new-in-requests).
- **An API key's new parts, decided by the administration.** `latet server new-parts` lists the cards
  of the API keys that wait for the administration, by kinds, places and counts, decides them whole
  or part by part, lists the keys' approvals and revokes them. Approving and revoking are in the
  administration log, `approval.new_part` and `approval.new_part.revoked`, never a value. See
  [Server administration](../reference/server-administration/#new-parts-of-an-api-key).
- **A release that learns what you approved.** When a release of Latet declares something people had
  to approve before, its first start lists each approval of exactly that thing as *Now known to
  Latet*: it lets nothing through any more, since Latet knows it, and it leaves the list 30 days
  later. On a server, each is written to the administration log as `approval.new_part.declared`.
- **The daily check of new agent versions lists new values.** Beside the members no request profile
  names, it lists the new values, ID forms, cache key forms and models it meets, by what a card would
  show, and fails on any of them.
- **Codex 0.172 works through Latet again.** Latet refused every request of Codex 0.172.0, the
  version of 2026-11-24, and of 0.171.0 before it. Codex now names each item it sends by an ID of
  its own (`at_…`, `ctco_…`); it asks by default for `gpt-6.2-sol`, a model of its own list that
  Latet did not know, as it did not know `gpt-6.1-terra`, `gpt-5.6-luna` and the others of that
  list; and it sends back OpenAI's ID of a freeform tool's call (`ctc_…`). These now pass, read and
  checked as before. Codex's `reasoning.context` and Claude Code's `thinking.display`, which Claude
  Code sends on every request, are named too, so neither waits for an approval, and Claude Code's
  `thinking.type: between_tools`, which Latet refused, now passes; a value a later version adds to
  `reasoning.context` or `thinking.display` is a new value, approved in the dashboard as above.

## 0.15.2 (2026-11-24)

- **A project's `unknown_members: check` no longer stops Latet.** A project may only set
  `unknown_members: refuse`, and a `check` written by hand in a project's entry under `projects` in
  `config.yaml` made the whole file invalid: Latet did not start, and `latet reload` failed. It is
  now left out, and `latet reload` and the daemon's log say which entry; the rest of the file
  applies, and the project follows your own `unknown_members`, as it did without that line.

- **A person SCIM manages is named by their ID.** On a server with Latet Enterprise, a SCIM token sets every value
  that names a person SCIM manages: their user name, e-mail and name. A token that leaked could move those values to
  an account it made, which a command naming the person by e-mail or user name, such as `latet server roles grant`,
  then reached. Such a person is now named by their ID (`u_…`) alone, which no token changes: the values a token sets
  no longer find them, in `latet server` or in the server's administration API. Update `latet` on the computers
  administrators use it from: an older one still finds such a person by name or e-mail. Two groups whose names differ
  only by a letter such as ß and ss are no longer taken for one another either: `latet server` refuses such a name,
  and the group is named by its ID. People added by hand are still named by e-mail or user name, and the dashboard,
  which names everyone by their ID, is unchanged.

- **A person whose account a sign-in made is named by their ID.** On a server with Latet Enterprise and
  `accounts: group` or `open`, a first sign-in makes an account with the name the ID token gives, and many providers
  let a person choose that name: someone could take a colleague's name before the colleague first signed in, and
  `latet server people code "Emily Carter"` then gave the code to the account that took the name.
  `latet server people code`, `disable`, `enable`, `remove` and `tokens` now refuse the name and the e-mail of a
  person whose account a sign-in made, as the Enterprise commands already did, and name them by their ID (`u_…`):
  `latet server people list` shows it, and now marks such accounts. The check is made by `latet` on the computer you
  run it from: update it there.

## 0.15.1 (2026-11-22)

- **A sync asked for is no longer left waiting.** On a server with Latet Enterprise, a sync asked
  for (**Sync now**, or `latet server terms run`) at the moment a sync of the same source began,
  such as the one a change to the sources starts, could stay shown as asked: that sync read the
  source but ended before the request was saved, so none took the request until the source's next
  sync at its interval, and `latet server terms run` waited its whole minute and printed *still
  running*. A sync that began when the request was made, or after, now answers it, whichever of the
  two is saved first. The terms synced and masked were right throughout.

## 0.15.0 (2026-11-21)

Latet 0.15.0 brings Latet Enterprise: on a Latet server, the features a company's security team
needs, in the same package and the same image as the Community Edition, and off without a license
file. On a server the tables change, so its instances stop once for the migration: read
**Upgrading**, at the end of this list, before you upgrade one.

- **Latet Enterprise.** The Enterprise features run on a [Latet server](../getting-started/server/),
  switched on by a license file. Their code is in the repository's `ee` folders, under the Latet
  Enterprise License, which the package and the image carry beside the Latet Sustainable Use
  License. The license file is signed by the licensor: `latet server license install` installs it,
  and the server checks it offline, with the licensor's public key that Latet carries. It covers a
  number of users, each enabled person and each enabled API key. A company can ask for a 32-day trial
  at [info@latet.ai](mailto:info@latet.ai). When a license ends, the server says so 30 days before,
  everything keeps working for 30 more days, and then reports, events and term sync pause. A trial
  has no 30 more days: once it ends, its Enterprise settings can be read, not changed. Neither lowers
  protection: the locked rules stay in force, and nothing leaves unmasked. See
  [Editions and license](../enterprise/).
- **Locked rules.** A company sets a floor on its server that no person and no API key can go
  below: a policy in the format of a rules file, set for every instance with
  `latet server policy set`. `latet policy check` reads a file first and says what it locks. A change
  below the floor is refused, naming the setting it lowers, and the dashboard shows each setting the
  company sets with a lock and *Set by your company*. With `exceptions: company`, only the company's
  exceptions count. See [Locked rules](../enterprise/locked-rules/).
- **Single sign-on, groups and roles.** People sign in to the dashboard with their company account
  through OpenID Connect (Microsoft Entra ID, Okta, Google, Keycloak and others); the identity
  provider creates, changes and disables their accounts and pushes its groups through SCIM 2.0; five
  roles (user, group lead, security, auditor, admin), given to people or to groups, decide who sees
  and changes what, on the **People and groups** page; and the people or groups an administrator
  chooses control each API key. See [Sign-in, groups and roles](../enterprise/sign-in/).
- **Reports, the administration log and events to your SIEM.** The server counts requests, masked
  values and stops by group, project, agent, API key and type of value, never a value itself: the
  **Reports** page shows them, with CSV and JSON exports, and the **Administration log** page shows
  what the server's administration did. The events and the log's entries go to Splunk's HTTP Event
  Collector, to JSON webhooks or to syslog over TLS. A `stopped` event gives its reason from the list
  *Why a request was stopped* of the reports page, `settings-changed` among them: a SIEM rule
  written against that list takes it in. See [Reports and administration log](../enterprise/reports/)
  and [Events to your SIEM](../enterprise/siem/).
- **Central approvals.** The company's security team decides the changes that lower protection, in
  place of the person who asked, who sees who decides and can withdraw the change but not approve
  it; an API key's changes go to the other people who control it. If the company chooses, the
  security team decides the Live Reviewer's texts too. An administrator turns it on with
  `latet server approvals set`. See [Central approvals](../enterprise/approvals/).
- **Synced terms.** The server reads a company's lists of customers, colleagues and project code
  names on a schedule, from a file or a web address (CSV, JSON or YAML), Microsoft Entra ID, or an
  LDAP directory such as Active Directory, and masks them for every person and API key it serves,
  without anyone typing them in. LDAP needs the new `ldap` extra, which the image has. See
  [Term sync](../enterprise/term-sync/).
- **Latet Enterprise's own connections, at every address.** The identity provider, a SIEM output
  (Splunk, a webhook or syslog), a term source at a web address, Microsoft Entra ID and an LDAP
  directory are reached at the next address their name's lookup checked when the connection to the
  one before fails, as a person's own destination is since 0.12.1. Once a connection is made, no
  other address is tried.
- **What a Community server shows of the edition.** `latet server status` ends each instance's line
  with its edition, *Community Edition* or *Enterprise Edition*, and the administration API's shared
  settings say `edition` too. A rule for everyone refused on a Community server says that with the
  Enterprise Edition such rules are the company's policy, set with `latet server policy set`, beside
  how to share rules by hand.
- **A server's answers to agents and programs, sandboxed for a browser.** On a server, every
  answer under an address for models (`/u/…`) and every answer of the applications API says
  `Content-Security-Policy: default-src 'none'; sandbox`: a browser that opens one runs no script in
  it and never treats it as a page of the server's. A cookie that a destination sets reaches the
  client only for that address and only when it does not bear the name of one of Latet's, and a
  destination's `Clear-Site-Data` is no longer passed on. HTTP clients ignore the new header.
- **The Live Reviewer's image, as it leaves now.** An image waiting in the Live Reviewer is painted
  again when its texts are masked again while it waits, after a change to the rules or the vault, so
  *As it leaves now* shows what leaves; before, it kept the picture painted when its text first
  waited. A waiting image is also served to the dashboard with the type its bytes really have, PNG,
  JPEG, WebP or GIF, never the one its request declared, under a policy that sandboxes it.
- **Steadier timing tests.** The two tests that time Latet reading a line of `key=value` pairs as
  long as a text can be now check that the whole line takes less than 30 times its tenth, which a
  reading that grows with the length meets and one that grows with its square does not, whatever the
  computer's speed. A slow runner no longer fails them.
- **Hermes Agent signed in with ChatGPT.** Three of its requests were refused since 0.11.0 and now
  pass, each by its exact form: a conversation started from its command line or its gateway (a
  session id of `local-` and 64 hexadecimal digits), a ChatGPT workspace's data residency
  (`x-openai-internal-codex-residency`, two lowercase letters or `no_constraint`, on ChatGPT's
  addresses alone), and a resumed conversation whose answers carry their phase (`commentary`,
  `partial_answer` or `final_answer`, on the model's own messages alone). Any other value is still
  refused. See [Hermes Agent](../agents/autonomous-agents/#signed-in-with-chatgpt).
- **A secret before an escaped quote.** In a tool's output that holds a JSON document, a secret
  written without quotes right before a quote the document escapes (`token=…\"`) was learnt with
  the backslash, and its fake took the backslash's place, so the document no longer parsed. The
  backslashes are read as the quote's now: the secret alone is masked, and the document stays whole.
- **A bearer token followed by dots.** The dots after a token, where a text cuts it short
  (`Bearer <token>...`) or ends a sentence with it, are no longer read as part of it when what comes
  before them is a whole token, not a placeholder such as `YOUR_API_KEY`: the token keeps its one
  fake, and a fake followed by `...` no longer stops a request.
- **A name in a call's condition.** In code, `f(access_token=fallback or "")` names a variable, as
  `f(token=fallback)` already did: it is no longer masked as a secret. A value with a digit is still
  masked, as before.
- **A secret learnt later, in the conversation's history.** When a later output shows that a value
  an earlier output named in passing is a secret (a token after `Bearer`), the earlier output is
  masked again from the next request, once, instead of being sent again in clear. Its text changes
  for the provider, so the provider's cache of the conversation starts again from there, once.
  Other values still leave as they left. Claude Code's requests are not concerned: Latet checks
  them and never rewrites them.
- **Claude Code 2.1.323.** Every one of its requests was refused, with *unknown member in message*,
  and nothing was sent. Its three new members pass now, each only as Claude Code sends it: a system
  message in the conversation that sets the effort from its turn on (`output_config` with `effort`
  alone), the context editing that keeps the earlier turns' thinking (`context_management`,
  `clear_thinking_20251015` with `keep: "all"`), and the effort `xhigh`, its default and one of the
  five values `--effort` takes. The effort `xhigh` passes on any request to Anthropic's API. A
  request exception approved before for a member under `context_management` or a message's
  `output_config`, or for a message's `phase` on OpenAI's Responses API, waits for approval again:
  Latet reads these members by their own rules now.
- **A field no request profile names yet, read and checked.** An agent stopped working behind Latet
  each time a new version of it added a member to its requests, until a release of Latet named that
  member. Latet now reads such a member whole, on every request, those it only checks and those it
  rewrites, checks it as strictly as a text it masks, and sends it as it came when nothing in it
  would be masked and it names no file, address, stored conversation or model: a mode, a flag, a
  number or a short token passes, and so does an object or a list of them. A web address, a file, an
  attachment, free text inside a provider's own item, encoded content or a sensitive value still
  stops the request, with the words of before. Such a member is never masked, and its name is never
  recorded: the dashboard lists *a field no request profile names yet, read and checked* among what
  let a request through, and a value found in one under the kind *New request member*.
  `unknown_members: refuse` refuses them as before, in your settings or on the **Rules** page; a
  project's settings and its repository's `latet.yaml` may only refuse, and with Latet Enterprise a
  company's policy can lock `refuse`. `latet doctor` and `latet server status` say which value is in
  force. See [New request members](../getting-started/upgrading-to-0-11/#new-members-and-values).
- **An MCP tool's schema, named.** When a value in clear in an MCP tool's parameter schema stops
  Claude Code's requests, which Latet's plugin cannot mask there, the error names the tool and says
  what to do: let the value through if it is not sensitive, or turn the server off. The dashboard
  shows the block as *Tool parameter schema*, with its own explanation. See
  [Troubleshooting](../troubleshooting/).
- **CLAUDE.md and your e-mail address, with Claude Code 2.1.322 and later.** In an interactive
  session Claude Code reads the context of the first message (your CLAUDE.md files, your memory,
  your e-mail address) before it starts Latet's plugin, and keeps that answer for the whole
  conversation. The plugin withheld it then, since it did not know yet where the requests go, and
  Claude worked the whole session without it; nothing was sent in clear. Now the plugin has Claude
  Code read it again as soon as it knows, and the first message carries it masked. With
  `claude -p`, the context of the SessionStart hooks, which arrived while the plugin was still
  starting, waits for it a few seconds instead of being withheld.
- **Claude Code's connection as it starts.** As it starts, Claude Code opens its connection with a
  `HEAD` call to `/api/hello`, with no body and no credential, and does not read the answer. Latet
  refused it, since no profile named it: nothing was sent, but each start left a blocked request in
  *Sessions*, shown as `/other`, and `latet doctor` listed it among the calls no profile covers. It
  passes now as it came, under a profile of its own, `anthropic.hello.1`: only as `HEAD`, only to
  Anthropic's destination, with no query and no body, and only with the headers a profile names.
- **A secret made of a word and signs alone.** A secret made of a word followed by signs alone, such
  as a bearer token (`Bearer abcdefghijk.........`, `Bearer abc---------`) or a value after `token
  =`, could get no fake: Latet took the word for a public prefix, as `sk-ant-` is one, and kept it
  along with the signs, so the secret's only fake was the secret itself. The request was refused,
  and so was every later request of the same conversation; nothing was sent. Its letters are now
  replaced, as any secret's are.
- **An address and the words around it.** When the name model was not sure that the city belonged
  to an address such as `via Garibaldi 12 a Bologna`, the street ended on the word before the city,
  and the street's fake took that word along (`via Mariani 90 p Bologna`). At the start of a
  sentence, the words before the street (`Abito in via Garibaldi 12`) were masked with it. The
  street is now masked alone, and the words around it stay as they are.
- **A secret's fake keeps only its vendor's prefix.** A secret's fake kept up to 24 letters, digits
  and separators from the start of the value. In a token whose random part holds `-`, `_` or `.`,
  that ran into the random part, and in a value assigned to a name (`my-company-prod-…`) it kept the
  value's words: those characters were sent to the provider inside the fake. A fake now keeps only
  the prefix the vendor puts before every key of its kind (`ghp_`, `sk-ant-api03-`, `AKIA`, and
  Latet's own `latet_pat_`), and draws every other letter and digit; a secret of any other type keeps
  none of its letters or digits, only its signs (`-`, `_`, `.`) where they are. A fake also drew a
  digit where the value has a digit, a capital where it has a capital and a small letter where it has
  a small letter, so it showed which places of a password such as `Summertime2024`, or of a key,
  hold a digit, a capital or a small letter. Now each run of letters and digits between signs is
  drawn from the kinds of characters it holds, at every place: a run of hexadecimal digits from the
  sixteen of them (`9f2c4e…`), `Summertime2024` from all 62 letters and digits; a recognizer of
  yours with `class: secret` keeps the shape it documents (`surrogate: shape`: the same kind of
  character at each place). A fake already in your vault stays as it is, so that
  a conversation under way sees the same fake; only a value you *Forget* gets a fake of the new kind
  when it comes back.
- **Latet's port, reserved on Windows.** Hyper-V, WSL and Docker reserve blocks of ports each time
  Windows starts, inside Windows' dynamic port range; where a program has moved that range down from
  49152, a block can take port 5283. The daemon then could not start until the next restart, and
  the advice Latet gave, `latet global-install`, could not help when the same block held its
  fallback ports too. The new `latet reserve-port` reserves Latet's port with one administrator's
  confirmation, so that Windows can no longer take it; where Windows holds it already, it moves
  Latet to a free port, with the agents `latet global-install` set up, and reserves that one. It
  asks before it changes anything, an agent cannot run it, and `latet reserve-port --remove` takes
  away the ports it reserved. The Windows installer offers it at its end where Windows may take the
  port; `latet start`, `latet claude` and the other wrappers name it where Windows holds the port;
  `latet doctor` names it too, with a failure where Windows holds the port and a warning where
  Windows may take it; and `latet global-uninstall` offers to take the reservations away.
  `latet global-install` now looks for a free port past the ports Windows holds, no longer from 5284
  to 5335 alone, and a port in an administrator's exclusion or in an IPv6 range alone is no longer
  taken for one Windows holds. See
  [Port 5283 is already in use](../troubleshooting/#port-5283-is-already-in-use).
- **Secrets in your agents' saved sessions.** The new `latet leak` reads the sessions Claude Code,
  Codex, OpenCode, Copilot CLI, Gemini CLI, Qwen Code and Hermes Agent saved on this computer, with
  Latet's own detectors, and lists the secrets in them in three lists: in clear, with no sign that
  Latet replaced them, so they may have reached the provider; replaced by Latet, whose fake left
  instead; and redacted. A secret shows its type, a hint that keeps only its vendor's public prefix
  (`ghp_…`), the agents, the sessions, the folders and the dates, never its value; a vendor's keys,
  the ones to rotate first, come first. It changes nothing and needs no network, and Latet's vault
  learns nothing from it. See [Secrets in saved sessions](../concepts/leaks/).
- **The German, French, Italian and Spanish versions, read again.** The documentation and the
  dashboard in German, French, Italian and Spanish were read again sentence by sentence against the
  English. Wherever they said something different, or less or more, they were corrected, along with
  their terms and phrasing.
- **The documentation's search in Italian, German and French.** In the Italian, German and French
  documentation, the search answered in English (*17 results for eccezione*): Starlight gives the
  search its words in Spanish alone, and Pagefind's own translations never reach a page built this
  way. It now answers in the page's language (*17 risultati per eccezione*).
- **Dependencies.** The `server` extra brings PyJWT, which checks the ID token of a company sign-in;
  the new `ldap` extra installs ldap3 and pyasn1, for term sync from LDAP; and httpcore, which httpx
  already brought, is a dependency of its own. The third-party notices list them.
- **Upgrading.**
  - **A server: the tables change.** 0.15.0 adds the Enterprise Edition's tables to every server's
    database, empty and unused without a license, so the instances cannot be replaced one at a time.
    Take a copy of the database with `pg_dump` and run `latet server migrate --check` with 0.15.0,
    which says that the tables change; then stop every instance, run `latet server migrate` once with
    0.15.0 and start the instances with it, as
    [Server operations](../concepts/server-operations/#upgrading-and-adding-instances) shows. In the
    Compose example, `ghcr.io/latet-ai/latet:latest` is 0.15.0 now: pulling it takes the same steps.
    Its migrations include 018 (`server_notes`), where the server notes that it recorded the new
    default for new request members below: `latet server migrate` applies it with the others.
    To go back, restore the copy and start 0.12.1.
  - **A computer:** `latet upgrade` (in Docker, `docker compose pull` then `docker compose up -d`),
    and nothing else: the Enterprise Edition is a server's.
  - **Without a license, the Enterprise Edition changes nothing:** no Enterprise page and no
    Enterprise setting. A script that reads `latet server status` finds the edition at the end of
    each instance's line.
  - **New request members: every installation, servers included, moves to `check`; set `refuse` to
    keep today's refusal.** A request member no request profile names yet is read and checked from
    0.15.0 on, no longer refused, without an approval. To keep the refusal, set `unknown_members:
    refuse`: in `config.yaml` on a computer, in a person's or an API key's settings on a server, or
    for everyone in the company's policy with Latet Enterprise. On a computer, `latet doctor` says
    so while `config.yaml` has no such key; `latet server status` says the server's value on a line
    of its own, a server's first start of 0.15.0 writes one `setting.defaulted` entry to the
    administration log, and an approval that moves settings from `refuse` back to `check` writes
    `setting.loosened`.
  - **To try Latet Enterprise:** ask for a trial at [info@latet.ai](mailto:info@latet.ai), and for
    term sync from LDAP install the `ldap` extra.
  - **No key's words made anew:** 0.15.0 makes no API key's words again.

## 0.12.1 (2026-11-09)

- **A destination reached at its other addresses.** On a server, a destination of a person's own
  whose name has several addresses is reached at the next one, in the order the system gives them,
  when the connection to the first is refused or not made in time, before anything of the request is
  sent. A system may give a name's IPv6 address first (Windows does for `localhost`), and a provider
  that answers on its IPv4 address alone is then reached there; a connection still open at one of
  them is used first, so an address that refuses costs its time once while that connection stays
  open. Only the addresses checked in that same lookup are tried, eight at most, within the time a
  connection has; a request that reached one is never sent to another, and a name with any address
  inside the server's network is still refused.
- **An unmask refused while settings change is no longer logged.** An unmask through the
  applications API was refused (`503`, *send it again*) when the key's settings began to be applied
  while it was being answered. It gave nothing back, yet it left an `apps.unmasked` entry in the
  administration log, and its retry left a second one. An unmask refused as it came in, while
  settings were already being applied, left none. The entry is now written only for an unmask that
  is answered, so each entry is an unmask that gave its texts back. A scan, mask or unmask refused
  while it was being answered is no longer counted in `latet_apps_texts_total` and
  `latet_apps_values_total` either.

## 0.12.0 (2026-11-09)

- **A request whose settings change before it leaves.** A request whose settings change between its
  decision and its send is refused as one whose settings changed while it was prepared: its agent is
  told to send it again and the history records a refusal, where before it was answered `500`
  *Latet could not send this request as it was decided* and recorded as an exchange. A request
  prepared and sent while a save is still being applied no longer leaves with the settings half
  applied: it is prepared again once they are all in place, or refused the same way. A save that
  fails partway puts back the settings that ran before it; should even those fail to run again,
  every request is refused the same way until a later save succeeds or Latet starts again.
- **New Claude Code headers.** On a request Latet only checks (Claude Code, Bedrock, Vertex), an
  `anthropic-*` header no profile names yet, or an `anthropic-beta` value of a new form, passes once
  the final check has read it, shown as *checked only*, as a new body member that holds text already
  does; a new `x-claude-code-*` header is taken off and counted. Claude Code keeps working on a
  release that adds one before Latet names it. A secret or a value of yours in such a header is still
  refused.
- **Upgrading a server from 0.10.** Making the prints of a vault kept by 0.10 no longer holds one of
  an instance's two index builds: the other identities' indexes are built meanwhile, and only the
  identities whose prints are not all made yet are served from PostgreSQL's lookup, as the upgrade
  steps say.
- **Python 3.14.** Latet runs on Python 3.14 too, and is tested on it beside 3.12 and 3.13. A new
  install on a computer without Python gets 3.14; `latet upgrade` moves an installed Latet to 3.14
  only where a 3.14 is already there.

## 0.11.1 (2026-11-06)

- **Claude Code's hint headers.** Set to send its gateway hint headers
  (`CLAUDE_CODE_GATEWAY_HINT_HEADERS=1`), Claude Code is no longer refused after a compaction or a
  tool call: `x-claude-code-compaction` and `x-claude-code-context-compacted` pass, held to their
  three values, and `x-claude-code-prev-tool-durations`, which names the tools that ran, is taken off
  and counted, as its subagent ids are.
- **A request sent while the settings change.** A request prepared while its settings were applied
  again (a save, or on a server a shared change) is prepared again under the new ones, as Latet
  already did when only the rules moved, instead of being refused with *could not account for every
  part of this request*. One whose route changed meanwhile, or whose settings changed after it was
  prepared, is still not sent, and its agent is told that the settings changed and to send it
  again; the history, the log and the dashboard say the same, under a reason of its own.
- **An answer streamed whole is recorded whole.** A streamed answer that reached its client whole is
  recorded whole even when the client closes the connection right after it, as a WebSocket turn
  already was; before, the history showed it as an error, its text left out.
- **A WebSocket the provider refuses is in the history.** A WebSocket whose handshake the provider
  refuses (`401`, `403`) or redirects, or whose provider cannot be reached, is recorded in the history
  as the same answer over HTTP is; before, it left no record.
- **The server's index of request exceptions.** A space built on several workers or instances at
  once no longer rewrites the index of the identity's request exceptions each time: it is written only
  when it changed, by one at a time, so the log no longer warns that it was not written, and `latet
  server status` never lists an exception revoked meanwhile.
- **A route gone between two AWS attempts.** When a Bedrock route is removed between AWS's two
  attempts of a request (the first answered with an expired token), the agent is told that no
  further attempt was sent and that the first may have arrived, instead of *no upstream for this
  path* alone.
- **Who approved a request exception.** An approved exception whose `issuer` (who approved it) was
  changed by hand waits for approval again, even when its approval time was also moved earlier;
  before, that earlier time kept it in force with the new `issuer`.

## 0.11.0 (2026-11-05)

Latet 0.11.0 blocks requests by default when a part of the path, query, headers or body is neither
inspected nor explicitly authorized. An empty body is not enough to allow a request. Required
provider credentials and signed components are preserved under their defined rules. Review your
routes and narrow exceptions before upgrading; calls previously sent unread may now be blocked. The
dashboard identifies explicitly allowed unread parts. A refusal tells the agent that nothing was
sent only when nothing was: when a second attempt is refused after a first one reached the provider,
the agent is told that no further attempt was sent and that the first may have arrived.
[Upgrading to 0.11](../getting-started/upgrading-to-0-11/) says what to check first, and
`latet doctor` lists what will stop.

- **The same on a computer and on a server.** A computer now refuses what a Latet server refused:
  a request whose body Latet does not read, content in a form it does not read, a WebSocket frame
  other than a turn. Claude Code's tool definitions are checked on a computer too. A request body
  is bounded at 32 MiB on a computer.
- **Calls without a body.** Listing the models and reading one pass on every provider Latet knows,
  Bedrock's inference profiles included, their query parameters read. Any other call is refused,
  naming no route of yours: files, uploads, batches, audio, image generation, moderations, a stored
  response, a Gemini cache's reads.
- **Headers and query parameters.** Each is read by a rule of its own. A header no profile names is
  refused, its name told to the agent alone. SDK telemetry and tracing headers (`x-stainless-*`,
  `traceparent`, the AWS SDK's `amz-sdk-*`, `x-goog-api-client`), Claude Code's subagent ids and the
  values it copies from its environment (`x-claude-code-agent-id`, `x-claude-remote-session-id`...),
  and Codex's `x-codex-turn-metadata` and `x-openai-subagent` are taken off and counted in the
  dashboard, and a `401` or `403` that follows says so ([the list](../getting-started/upgrading-to-0-11/#headers-latet-takes-off)). On a request Latet only
  checks, the body still leaves byte for byte. A compressed request body leaves compressed again
  from what Latet read, never as it came, so a file name in its gzip header or bytes after its
  compressed data never reach the provider; on a request Latet only checks, a compressed body is
  refused, with words that say to send it uncompressed. A query parameter no profile
  names is refused, its name told to the agent alone. A request refused for a header, a query
  parameter or its route is in the history with that category, no header kept; a WebSocket refused
  so is closed with code 1008 and a reason that says the same. Headers you set for an agent (`ANTHROPIC_CUSTOM_HEADERS`, Codex's
  `http_headers`, `COPILOT_PROVIDER_HEADERS`) are refused until an exception names them.
- **Every member of the body.** A member no profile names is refused, naming where it is, never its
  name; on a request Latet only checks (Claude Code, Bedrock, Vertex), a new member holding text
  passes once checked, shown as *checked only*. Codex's `client_metadata` is taken out before the
  request is masked. Model ids pass by their providers' documented forms; a Bedrock ARN, a Vertex
  project, a gateway's own model name or an `api-version` is listed in `request_resources` first.
  On OpenRouter a model passes as `anthropic/`, `openai/` or `google/` followed by that provider's
  model, or as `openrouter/auto`; another provider's model there is listed first too.
- **What the provider gave back.** Thinking signatures, encrypted reasoning, compactions and web
  search results pass when Latet saw them come from the provider in that conversation, on any
  instance of a server; after a computer's daemon restarts, a built-in rule lets the provider's own
  encrypted fields through, in the model's turns and to the provider's own address alone. A
  conversation through a company gateway that relays thinking signatures is refused after a restart.
- **Gemini's own tools and code.** The code Google runs for the model and what that code printed,
  and the inputs and outputs of Google's built-in tools (Google Search, URL context, Maps, File
  Search), are now masked, as a function's call and its result are; 0.10 left them as written. The
  model's thinking is still left as it wrote it.
- **Images and documents.** A request with an image is sent only once Latet has read its text:
  without text recognition, or with `ocr: off`, it is refused with words that name
  `latet ocr install`. `images: allow` no longer sends an image Latet did not read, and documents,
  audio and images by their address are refused. On a request Latet only checks, every byte of an
  image is accounted for: a photo's location, a camera's maker notes, a thumbnail, a second image
  and the video of a motion photo are refused with how to remove them, and an original WebP image
  is refused; QR codes are not decoded. Requests Latet rewrites send images written anew without
  their metadata.
  On a server whose text recognition is not available (it failed to load),
  `latet_ocr_unread_total{reason="unavailable"}` counts each refused request or WebSocket turn once,
  however many images it carries.
- **A project where Latet is off sends nothing.** Its requests are refused, over HTTP and over a
  WebSocket, with words that say how to turn Latet on there or reach the provider directly.
  `latet project off` and the dashboard's switch say so first. `latet serve --passthrough` is
  removed: the hidden flag exits with a message.
- **Trusted and claimed projects.** A folder a request names (`x-latet-project`, the working folder
  Codex, OpenCode and Gemini CLI write) only adds protection: its project's loosenings and request
  exceptions do not apply, and a claimed project that is off is refused. A project is trusted through
  the Claude Code plugin's binding, which ends after 30 minutes without a call, or through a launch
  key. Claude Code's calls before the plugin's first call are decided with your own rules alone.
- **Launch keys.** `latet claude`, `latet codex`, `latet opencode`, `latet gemini` and
  `latet copilot` give the agent a secret key of that launch, in its own headers setting, which Latet
  checks and takes off; Codex on its built-in providers, Codex before 0.115, OpenCode before 1.19.5,
  Gemini CLI in ACP mode, Copilot CLI outside Chat Completions and `latet run` pass none, and the
  launcher says so in a sentence. A live key in a tool's
  output is masked like Latet's token. The dashboard shows each request's project as trusted or
  claimed, and its launch as *Launched by Latet, key verified*, *Launched by Latet, key missing*,
  *Bound by the Claude Code plugin* or *Not launched by Latet*; `latet doctor` names the agents seen
  without their key, and a Codex, OpenCode or Gemini CLI too old to carry one.
- **Request exceptions.** `request_exceptions` names exactly what it lets through (a header, a query
  parameter or a body member, on one destination and one request profile), for every request of
  yours or, under a trusted binding, one project. Each waits for your approval, lasts 30 days by
  default and 90 at most, with a warning seven days before its end, or is made permanent on purpose,
  marked so and listed by `latet doctor` and `latet server status`. A profile revision that changes
  what one names stops it until you approve it again. No exception applies to a WebSocket in 0.11.0,
  or to a body member inside a provider's item or an image's source, and none names a whole route:
  the dashboard offers none there. With the history off, the requests each one let through are counted
  in memory, and summed over a server's instances. A server keeps an index of each person's approved
  exceptions in PostgreSQL, which `latet server status` reads: ids, kinds of scope, ends and states
  alone, never what one names or its description.
- **Visible coverage.** Each exchange in the dashboard says how its request was covered: blocked,
  every part read, or let through by a named rule or exception, with the headers and members its
  profile took off and its request profile. An exchange recorded before 0.11 is never shown as
  verified: it says *Recorded by an older Latet. How much of this request it read was not recorded,
  so it is not shown as verified.* Nor is one that let a part through unread, or a check of the
  Claude Code plugin's.
- **What logs keep.** Logs, the history's metadata and a server's decision records keep fixed
  categories and route templates, never a header's or a tool's name, a value or a request's path as
  sent.
- `latet doctor`, and the daemon's first 0.11 start in its log, list by kind and count what 0.11
  stops that 0.10 sent: projects with Latet off, text recognition not installed or off,
  `--passthrough` in an entry that starts Latet, and the calls in your history that no profile
  covers.

- The project folders in your settings are stored in canonical form: backslashes and an upper-case drive
  letter on Windows, and no trailing separator (`C:/work/shop/` is kept as `C:\work\shop`). Each
  project's id is unchanged, and so are the settings that apply to it.

- A person's vault on a server is held whole in memory when it has 35,000 values or fewer as its space
  is built (about 1.6 KB a value on each instance and each worker that serves the person, counted in
  the space's memory): the person's
  texts are masked without asking PostgreSQL for their values, about twice as fast as looking them up.
  Past 35,000 values a person's space keeps in memory the values the person used last
  (`key_working_values`) and finds every other one in PostgreSQL, as an API key's does: a person's
  space of 200,000 values takes 24 MB, where 0.10.0's took 495 MB. Either way each
  request first asks PostgreSQL what the other instances changed, so a value kept or forgotten on one
  instance is seen by the next request on any other
  ([Server operations](../concepts/server-operations/)).
- **A server masks faster.** The detectors run fewer patterns over each text, the texts of an
  applications call are read together, and an instance finds an API key's or a person's values
  through prints of its vault's words held in memory (about 15 MB for a million values), asking
  PostgreSQL only for the words that may be a value or a fake. Measured on one instance on the
  documentation's computer, an API key of 200,000 values masks 871 log lines a second and unmasks
  2,960, where 0.10.0, measured the same way, masked 350 and unmasked 2,114; one of 1,000,000 values
  773 and 2,967, against 304 and 2,014; a new key masks 191, against 153. The goal of 1,000 lines a
  second at those sizes is not reached ([How fast it is](../applications/#how-fast-it-is)).
- **The upgrade stops the server once.** 0.11 adds to each word row of a vault a place for its print and for the
  count of the change that wrote it last: stop every instance and worker, run `latet server migrate` once, and
  start them on 0.11. A vault kept by 0.10 gets its prints after the restart, in the background, once, on one
  instance at a time, while its requests and calls are answered through PostgreSQL's lookup, more slowly, none
  refused; each instance then builds its index of them, in 1.5 seconds for 1,000,000 values ([Upgrading a
  server](../applications/#upgrading-a-server)).
- `latet server migrate`, and `latet server init` on tables a migration is due for, change nothing
  while an instance of the server is alive, of 0.10 or 0.11, or while Valkey does not answer: they say
  how many instances are alive and of which version, and exit 2. An instance of 0.10 counts as alive
  for 30 seconds after it stops. Once the migrations are applied they ask again, and when an instance
  came alive meanwhile they say so and exit with an error (`migrate` 1, `init` 2): an instance of 0.10
  left running on the tables of 0.11 would go on serving requests without reading them as 0.11 does.
- `latet server status` lists an instance of Latet 0.10 still alive beside those of 0.11, by its id,
  as Latet 0.10 or older, and says when its list was cut at its bound (`instances: the list is
  partial, cut at its bound: an instance may be alive and not listed`, and `instances_whole` false in
  its answer).
- **Reading every part of a request costs time.** Measured on one instance at the median, against
  the same release without that reading: a small chat request takes about 1 ms more on a computer
  (2.02 ms against 0.94) and on a server (6.99 ms against 5.95); a request of 4,000 slots takes 3.8
  times as long on a computer (362 ms against 96) and 1.4 times on a server; a request of 500 texts
  masked before and one new 2.8 times on a computer (36 ms against 13) and 1.16 times on a server.
- `latet server run --workers N` (or the `workers` setting) runs N instances of the server on one
  machine, on the one port, each a process of its own, so that a server uses more of its cores. On
  Linux each worker listens on the port with a socket of its own, and the kernel spreads new
  connections across them by a hash of each connection's addresses and ports: many connections
  spread evenly, a few long-lived ones, such as a load balancer's, can still land unevenly. The
  process that starts the workers holds the port the whole time, and only programs running as the
  server's user can listen there beside them, so that user runs Latet alone. Measured on Linux
  through the applications API, eight workers mask 6.28 times what one masks and unmask 5.21 times,
  each taking 185 to 227 MB with an API key's space of 200,000 values. Several workers are refused on Windows,
  and on macOS they share one socket ([Server operations](../concepts/server-operations/), Several
  instances on one machine).
- Fixed: `latet upgrade` named only name detection and the text in images in what it installed, and
  uv, which installs a tool with exactly the extras its requirement names, took the others away: a
  server installed with `latet[server]` that it upgraded lost psycopg and redis, and
  `latet server run` then refused to start. The upgrade now names every extra the installed Latet
  has, as uv's record of its install lists them (where that record is missing or cannot be read,
  each extra whose packages are all installed), beside name detection and the text in images; where
  those two cannot be installed, the other extras stay. `--to` and the upgrade's own window on
  Windows keep them too, and so do the installers, run again over a Latet installed with other
  extras, as uv lists them (a uv too old to list them gives none, as before).

  An upgrade runs the code of the version installed, so a Latet up to 0.10.4 still names only name
  detection and the text in images on its way to this release. A server on 0.10.4 or earlier
  therefore takes this release once by another way: the command it was installed with, naming
  `server` and its `UV_*` folders, or the installer fetched again from GitHub and run with those
  variables. A server whose upgrade has already taken `server` away gets it back with that command
  ([Server operations](../concepts/server-operations/), Upgrading a Latet installed as a host
  service).
  Where the extra is missing, `latet server run` now gives that command with the other extras in it,
  and `latet upgrade` and Troubleshooting say which extras `LATET_SOURCE` names for an install by
  hand.
- Fixed: `latet upgrade` installed in uv's own tool folder whatever folder the Latet that runs is in:
  a server installed with a `UV_TOOL_DIR` of its own, as Server operations says, was never upgraded,
  and a second Latet was installed and started in the home folder of the account that ran the
  command. `latet upgrade` now stops there before anything changes, and prints the command to run
  instead, with the folders it found. Server operations has a new section on upgrading a Latet
  installed as a host service, and Installation points a server to it.

## 0.10.4 (2026-11-04)

- Fixed: on Windows, local name detection could stop finding names when Latet ran inside an app
  installed as a package, such as the Claude desktop app. Windows keeps such an app's files in a
  folder of the app's own (`...\Packages\Claude_...\LocalCache\Local\latet`) and shows them at the
  usual place, so the name model's folder could be found at the usual place while its files were in
  the app's folder, also when it was reached through a link to the usual place. ONNX Runtime, from
  version 1.24 on (an install gets 1.30.0 now), then refused to load the model ("External data path
  escapes model directory"), and requests went on with names left in clear: only the daemon's log
  said that the local name model could not be loaded. Latet now opens the model from the place its
  file really is, and names are found again. Everywhere else the model loads as before.

## 0.10.3 (2026-10-29)

- Fixed: on a Latet server, a settings save that checks destination names (from the dashboard or the
  administration) went on to start a lookup for the next name after one lookup had used up the save's
  whole time, when the system clock had not moved on yet (seen on Windows). It now starts none: those
  names are checked when the server connects, as names that do not answer in time already were.
- The [security](../security/) page explains how Latet groups requests into conversations: the
  headers and fields it reads, the opening of the history it uses when there are none, why two chats
  that open the same way can share a conversation and restore each other's values, and that each
  server identity keeps its own vault and conversations.
- A version is published only once the complete CI of its exact commit on `main` has succeeded: the
  release workflow checks it before it builds anything, and stops otherwise. The new page
  [Releasing Latet](../releasing/) describes the steps, the contributing guides link to it, and the
  pull request template asks which checks were run, who reviewed the change, and where the evidence is.

## 0.10.2 (2026-10-28)

- Fixed: a secret shorter than twelve characters (`password=1234`, `token=ab12f3`) got a fake of its
  own shape, four digits or six hexadecimal digits, which a later text could hold by chance inside an
  id or a number. The applications API's unmask, which reads every fake of a key's vault, then put the
  secret there: a log line that never held it came back changed (`request_id=347bf309420a2290` as
  `347bf573020a2290`), and its mask took the fake found inside a word for a value of its own. Such a
  secret now gets a longer fake of the same kinds, its signs in place: fifteen digits for a number
  (its sign and decimal point kept, so that a JSON number stays one), twelve hexadecimal digits for a
  hexadecimal value, otherwise twelve letters and digits. A secret of twelve characters or more, and
  personal data, keep fakes of their shape. A short fake given before (eight characters or fewer)
  stays, as every fake does. A conversation, on a computer or a server, puts it back as before, inside
  a word too, as it restores only the fakes it was shown. The applications API's unmask puts it back
  only where it stands as a whole word, with no letter, digit or underscore next to it: where such a
  secret's value was masked inside a longer word or number (`postgres` in `postgresql://`, `1234` in
  `order_id=9912343`), unmask leaves its fake there. A fake of 9 to 11 characters is put back as
  before everywhere. A recognizer of yours of the `secret` class keeps the fake its rule gives, of the
  value's shape; one of eight characters or fewer is put back as a short fake given before is. Upgrade
  every instance of a server: one still running 0.10.0 gives new short secrets short fakes, and those
  stay too.
- Fixed: a request Latet refuses before masking it (its masking fails, or, on a server, its body would
  decode past `max_request_mb`) showed in History as sent unread, with an error, though nothing was
  sent. It now shows as blocked and not sent, with its reason in Latet's words and the size of its
  body, and on a server the stops metric (`latet_agent_stops_total`) counts it.
- Fixed: a text masked before the vault learnt a value around a value already masked in it kept the
  rest of that value in clear when it was masked again. An IBAN glued to letters on both sides
  (`MarioIT60X0542811101000000123456Ferri`) that held a secret the vault knew had only that secret
  masked; once a later text taught the vault the whole IBAN, the same text masked again as it was
  masked before (by a later applications call, in a new conversation, or within the same call or
  request) still showed the IBAN's other characters. A name learnt whole (`Mario Rossi`) around a
  surname masked before (`Rossi`) left `Mario` in clear the same way. The final check did not stop it,
  as no whole value was in clear. Such a text is now masked again, whole. A conversation's text that
  never left (its request blocked or given up) is masked anew too; one that left is sent again as it
  left, as before.

## 0.10.0 (2026-10-27)

- The applications API: a Latet server answers `POST /_latet/apps/v1/scan`, `mask` and `unmask` for an
  API key's tokens, so that an application masks its log lines or its documents with the key's fakes
  before they leave, and a tool with the right token puts the real values back. The same value gets
  the same fake in every call, on every instance, for as long as the vault keeps it. A call takes up
  to 1,000 texts and 8 MiB (the server setting `apps_request_mb`), as `prose` or `data`; `mask` runs
  the key's local reviewer on every text before it answers, `scan` changes nothing, and the Live Reviewer never holds an application's text. Every
  unmask is an `apps.unmasked` entry of the administration log (the token and how many values, never
  a value), written before its answer; the metrics count the texts and values by operation. It
  exists on a server only. See [the applications API](../applications/), with a page for
  [logs](../applications/logs/) and one for [RAG](../applications/rag/), and the
  [HTTP reference](../reference/apps-api/) with an OpenAPI description.
- Values of an API key's vault can be forgotten, when a person asks that their data leave it: an
  administrator runs `latet server keys forget KEY --file FILE` (one value a line, or typed in the
  terminal, never on the command line), and an application calls `POST /_latet/apps/v1/forget` with a
  token given the new `forget` permission, which no other permission brings and a key's first token
  does not have (`keys add-token KEY NAME --forget`). Each value is found exactly as written and goes
  with everything of the vault that names it, the local reviewer's remembered answers that found it,
  and what the key's conversations and history keep of it, on every instance once the calls already
  running there end: its old fake restores nothing and is never given to another value, and the value
  gets a new fake and a new entry if it is met again. Each call is a `key.forgotten` or `apps.forgotten` entry of the administration
  log, with counts and never a value, written in the forget's own transaction. `latet-client` has
  `forget()`. See [forgetting values](../applications/forget/).
- An API key can have several tokens, each with its own permissions among `scan`, `mask` and `unmask`
  (and `forget`, above): `latet server keys add-token KEY NAME --mask --out FILE`, `keys tokens KEY`
  lists them and `--revoke` stops one, `keys rotate KEY --token ID` rotates the one named. A key's first
  token, and every token made before this release, keeps scan, mask and unmask, so existing keys work as
  before.
  Only a key's first token has an address for models and serves agents through the plugin's bridge: a
  token made with `keys add-token`, whatever its permissions, calls the applications API alone, so that
  each of its restores is an `apps.unmasked` entry. The administration log records `token.added`, and
  `key.rotated` names the new token and the one it replaced.
- An API key's vault lives in PostgreSQL: an instance keeps in memory the values the key used last
  (`key_working_values`, 5,000 by default, about 10 MiB a key) and finds every other one through a
  keyed index of the words of its values and fakes, once a call, so a key's vault of millions of values
  works on every instance and a value found once is still masked wherever it appears. Short secrets
  that no word finds when letters are glued to them are held in memory for good, the newest
  `key_held_secrets` of each key (1,000 by default, about 2.2 KB each). An instance's connections to
  PostgreSQL are the server setting `database_pool` (10 by default). A person's vault is unchanged.
- An API key can have a vault limit of its own, above or below the server's `vault_limit`:
  `latet server keys limit KEY N` (1,000 to 100,000,000), `default` for the server's. A full vault
  refuses the applications call that would add a value (507) and lets nothing of it out. The status
  and `latet_vault_near_limit` weigh each identity against its own limit.
- `latet-client`, a light Python package under the MIT license, released on its own, calls the
  applications API (`Latet` and `AsyncLatet`), with a LangChain document transformer and runnables
  for LangGraph (`pip install "latet-client[langchain]"`).
- `scripts/bench_apps.py` measures a server's applications API on log lines and documents. On one
  instance, masking runs at 189 log lines a second for a new key and 410 to 440 for a key of 200,000
  to 1,000,000 values, unmasking at 1,498 to 2,691; a document of 20 KB takes 77 to 95 ms to mask.
- Upgrading: `latet server migrate` adds the tokens' permissions and the index of the keys' vaults
  (migrations 006 to 012); every instance needs it before it starts again. The first instance that
  builds each API key's space makes the words of its vault once, before that key's first call is
  answered: about 40 seconds for 200,000 values, four and a half minutes for 1,000,000. The first
  forget of each API key's values indexes once what its local reviewer remembered and its history
  kept before the upgrade (about 70 microseconds an answer of the reviewer, more for a history's
  texts): on a key with much history it takes minutes, `keys forget` waits up to five minutes a call,
  and a forget that stops waiting is safe to repeat. Stop every instance of the older version before
  the new ones start.
- Fixed: on a server, a fake whose value was forgotten (an entry forgotten in the dashboard) or that
  was given anew (one that showed its value) could later be drawn for another value, so that a text
  masked before would be unmasked to that other value. Such a fake is now retired: the vault keeps its
  keyed hash alone, tied to no entry, and gives it to no other value, an API key's forget included.
  Fakes freed before the upgrade are not known, and are not retired (migration 012).
- Fixed: one long line of `key=value` pairs (a minified log, a tool's output of hundreds of kilobytes on
  one line) took a time that grew with the square of its length to mask: about two minutes for 2 MB.
  It now takes about two seconds.
- Fixed: a SCIM token of a Latet Enterprise server (`latet_scim_` and 43 more characters) went to the
  model in clear when an agent sent it on its own, in a sentence, or in a value whose name does not
  point at a secret; only a name such as `token` or a `Bearer` header masked it. It is now masked
  wherever it appears, like Latet's other credentials, as `LATET_SCIM_TOKEN`: its fake keeps the
  prefix and the length, and the policies, the allow list, the restore of your own tools and the
  check of outbound tool calls treat it as they treat a personal token.
- Changed: the bridge token (the Claude Code plugin's, for the daemon on your computer) and a person's
  one-time code now start with `latet_brg_` and `latet_code_`, so that Latet masks them wherever an
  agent sends them, as `LATET_BRIDGE_TOKEN` and `LATET_ONE_TIME_CODE`, with a fake that keeps the
  prefix and the length. Before, only a name such as `token` masked them, and one written alone, in a
  sentence or in a command went to the model in clear. New ones have the prefix: the first bridge
  token of a computer and of a server space, and each code from `people add` and `people code`. Those
  made before stay as they are and keep working, so that nobody is locked out by the upgrade: a code
  until its 24 hours end, a bridge token until it is replaced. Until then Latet masks them by the name
  they are written under, as before. To replace an old bridge token: `latet stop`, delete
  `bridge.token` in the data folder, `latet start` (it makes a new one) and `latet agents apply` (it
  writes the new token into your agents' settings); the security page says so.
- Changed: the logs also leave out what follows `latet_scim_`, as for the other Latet tokens, and the
  whole of a bridge token (43 characters after `latet_brg_`) or a one-time code (32 after
  `latet_code_`): a word that only begins like one, such as `latet_code_review`, stays readable.
- Changed: the commands and settings that refuse a secret pasted where a name, a label or a token of
  another kind goes (`latet server` arguments, an administration token's label, the metrics token
  file, the reviewer's key file) also refuse a SCIM token, a bridge token and a one-time code (this one
  by its whole shape, so that a label such as `latet_code_review` is still a label).
- Fixed: a phone number written right after an equal sign in a log line was not found, and went to
  the model in clear (`phone=+39 347 123 4567`, `tel=+393471234567`, `mobile=0039 347 123 4567`).
  With a field rule or strict data mode on the key, an unquoted value ends at its first space, so
  only `+39` was masked and `347 123 4567` stayed. A number with `+` is now found after `=`, `/`,
  `#`, `_` and `.` as it was after a colon or a comma; one with `00`, or without a prefix, only after
  an `=` whose key names a phone: its last word is `phone`, `tel`, `mobile`, `cell`, `fax` and the
  like, or `number`, `num` or `no` after one (`phone_number`, `mobilePhone`, `tel_no`). A key that has
  such a word among others is not one (`cell_id`, `mobile_version`, `phone_count`), and neither is
  `count=3471234567` or `id=0012345678901`: they stay values. A field rule's or strict data mode's
  unquoted value takes in the spaced groups of a phone number that begins it. Values in quotes and
  JSON lines were found before.
- Fixed: a password, a token or any secret in a `key=value` pair in the middle of a line was masked
  only when its value looked random enough for the rules that read that, or when the line began with
  it: `INFO login ok password=Winter2024x` went to the model in clear, and so did `token=`,
  `secret=`, `pwd=`, `api_key=` and a value in quotes, after other words in a log, in parentheses, in
  the query of a URL, before or after other pairs. The value of a pair whose key names a secret is now
  masked wherever the pair stands, after `--` in a command too (`mysql --password=...`; not an option
  whose name ends in `arg`, `option` or `flag`, such as `--pass-arg=...`, which takes the name of
  something), and a quoted literal after a strong name (`password`, `secret`, `api_key`,
  `access_token`...) is masked after a colon or a spaced equal sign as well (`{ password: 's3cr3t' }`,
  `SET password = '...'`); an unquoted value there (`password: Optional[str]`,
  `user, password = proxy_auth`) is left alone. Placeholders (`{token}` too), names of variables in a
  call (`f(token=auth_token)`), calls, comparisons (`token==expected`), a closing backtick of a
  markdown code span, a quoted piece of a concatenation, numbers and keys such as `token_count` or
  `password_file` are left as they were.
- Fixed: a status word after a secret's name was masked as a secret: `auth=failed`, `token=expired`,
  `api_key=missing`, `password=invalid` in a log. They are left now, under any name, and so is a
  value of the shape of a status under a name that ends in `status`, `state`, `result`, `results`,
  `outcome`, `scheme`, `changed`, `reason` or `error` (`auth_status`, `token_error`,
  `password_changed`): a lowercase word of 20 characters at most with one `-` or `_` at most, a
  number of 10 digits at most, a time, a date or a boolean, for it says what a check found, not the
  secret. Any other value under those names (`password_changed=Winter2024x`,
  `token_state=Ab3x9Kq2Lm`, a passphrase such as `correct-horse-battery-staple`, a longer number or a
  card number) is masked, as before. A status word is
  lowercase and one of `ok`, `fail`, `failed`, `failure`, `denied`, `refused`, `rejected`,
  `accepted`, `granted`, `success`, `succeeded`, `error`, `expired`, `missing`, `invalid`, `valid`,
  `required`, `present`, `absent`, `revoked`, `rotated`, `refreshed`, `pending`, `unknown`,
  `anonymous`, `unauthorized`, `forbidden`, `enabled`, `disabled`, `active`, `inactive`, `skipped`
  and `passed`. Any other value after a secret's name is still a secret, and so is any value under
  a name that ends in `reset`, `source`, `arg`, `option` or `flag` (`password_reset=...`,
  `token_source=...`), except a status word. A vault that learnt one of these words or values as a
  secret before (`failed`, from `auth=failed` under 0.9.10) keeps masking it as a value it knows,
  wherever it appears, until it is forgotten in the dashboard (an API key's: `latet server keys
  forget`).
- Fixed: a request that Latet only checks and stops named one value twice when two detectors found
  it: the 40-character key of the tutorial's stopped request read `ASSIGNED_SECRET[40],
  GENERIC_API_KEY[40]`. Findings of one class that are the same text in the same place are now one
  value, named as the masking names it (`GENERIC_API_KEY[40]`), in the error, the dashboard and the
  Claude Code plugin's answer. Findings that only overlap, such as a private key read whole by one
  rule and by its body by another, are still listed apart. When several rules find the same text, a
  rule made for one kind of value names it over the general ones (gitleaks' generic key rule and the
  pair of a secret's name): a GitHub token after a name, `GITHUB_TOKEN=ghp_...`, is a `GITHUB_PAT` as
  when it stands alone, and stops a request as `GITHUB_PAT[40]`, where it was a `GENERIC_API_KEY`.
- Changed: a field rule that lets `password` through (a type your policies let through) no longer
  leaves in clear a quoted literal after a strong name on one JSON line
  (`{"user": "ada", "password": "..."}`): the pair is masked all the same, as it was when the object
  was written over several lines. A rule leaves in clear what only it finds, as the
  [profiles](../concepts/profiles/) page says.
- Fixed: a line that ends right after a secret's name stopped the request. `DB_PASSWORD=` at the end
  of a line, a YAML `secrets:` or `auth:` with its block below, and `const accessToken =` with the
  value on the next line made masking fail (an `IndexError` on the empty value), so the gateway
  refused the request, and every later request of a conversation that carried such a file. This was
  in every release.

## 0.9.10 (2026-10-25)

- Fixed: a value of a type your policies let through (`allow`) left in clear what was written inside
  it. With `EMAIL: allow`, an IBAN written in an address
  (`IT60X0542811101000000123456.ops@acme-intra.it`) was left in clear with it: the final check
  stopped a request whose tool output or message carried it, but the model's own texts, which the
  gateway masks again in each request and the check does not read, sent it in clear. A value of a
  type that is masked written inside one let through (an IBAN, a card number, a value the vault
  knows) is now masked where it sits, and the rest stays as written; a secret or a term of yours
  there masks the whole, as before, and an address keeps its own domain. A term or a field rule of a
  type let through leaves in clear what only it finds, no longer what a detector of a type that is
  masked finds there.
- Fixed: a vault ran out of fakes where it held more values of one kind than Latet's lists have
  fakes, and the request stopped ("no collision-free surrogate"): a log of a service's customers
  with a few hundred public IP addresses, about a hundred addresses of one word at a mailbox
  provider (`luca@gmail.com`) or two thousand `first.last` ones, a few dozen of your terms of one
  word, towns, people named by a first name alone, streets without a number. Once the fakes of a
  value's form are taken, a new value now gets one written as people write such values: names of
  both languages, then digits after the name (`luca84@gmail.com`, `luca.rossi84@gmail.com`), a given
  name more, more company words, a town made from a family name (`Borgo Ferri`), and in the end the
  value's own shape. Public IPv4 addresses also take the benchmarking block, which is never routed on
  the internet either: 198.19.0.0/16 first, then, once every address of it and of the documentation's
  blocks is taken, 198.18.0.0/16, where proxies in fake-ip mode give the hosts they resolve their
  addresses (130,048 fakes more in all).
  Values already in the vault keep their fakes, and a new value gets the fake it always got wherever
  that one was free.
- Fixed: a value met where a query writes its spaces as `+`, such as a phone number known as
  `333 1234567` and met as `333+1234567` in a link, was masked, but where the model wrote its fake as
  it reads (`345 7654321`), the agent got that fake and not the number. The vault now records how
  each value was found, as it is written or where its escapes read, and a value of any kind found
  the second way gets its fake's reading back. Values kept before this release keep the rule of
  0.9.9. The vault gains a column for it: on a computer when the vault opens (0.9.9 still opens such
  a vault), on a server with `latet server migrate`, which every instance needs before it starts
  again.
- `latet upgrade` copies what the new version may change before it changes anything: the vault, the
  history and the settings, into `backups/before-<version>-<time>` in Latet's data folder, and says
  where in one line. The values in the copy stay encrypted with this computer's key, which is not
  copied. Three copies at most are kept, the older ones deleted once the next is complete; an
  upgrade to the version already installed takes none. An upgrade whose copy cannot be made, or
  with no room on the disk for it beside the copies there and for the install, stops with nothing
  changed and says how much room it needs. The copies follow what you remove: *Forget* takes a value
  out of them too, clearing the history clears theirs, and their history is kept no longer than
  yours. A copy is changed by deletions alone, never brought to a newer version's form, so it can
  still be put back; one that another program holds at that moment is done the next time, and
  before it is put back.
- `latet upgrade --to VERSION` installs that release instead of the latest. Going back to the
  version a copy was taken under, it offers to put that copy back: it says how many values the vault
  has learnt since, which would be lost, and keeps your data as it is unless you choose otherwise at
  your terminal. Your files as they are are copied first, and if putting the copy back fails half
  way they go back in their place. An agent cannot run `latet upgrade --to` an older release.
- The server's operations page says to take a copy of the database with `pg_dump` before pulling a
  new image and running `latet server migrate`, and how to go back with it.
- Forget, clearing the history and its retention leave nothing of what they delete in the vault's or
  the history's file: it is overwritten at once where it was, and the journal is written into the
  file. When another program is reading the file at that moment, the old page stays in it until the
  next Forget, or until Latet stops. On a computer, Forget also deletes the local reviewer's
  remembered answers that hold the value (a text comes back, it is read again). 0.9.9 deleted the value, but its bytes (sealed,
  and its fake in clear) stayed in a free page of the file until SQLite reused it, and the reviewer's
  answers kept it for up to 90 days. Values forgotten before this release may stay in a free page until
  then.
- A test of the history's timer, which failed now and then on a busy computer running the tests in
  parallel (it allows five seconds between two of its steps), is a timing test, as the others that
  measure time are.

## 0.9.9 (2026-10-25)

- Fixed: two values Latet already knew, or two of your terms, that overlap in a text left the end of
  the second in clear: with *Anna Maria* and *Maria Rossi* both known, *Anna Maria Rossi* went out
  with *Rossi* in clear, unless the two had been learnt far apart. Values that overlap are now found
  each, and the whole of them is masked; a value repeated (*Mario Rossi Mario Rossi*, with *Rossi
  Mario* known too) is still masked occurrence by occurrence, with the same fake each time. Overlaps
  are looked for up to a bound in each text: past it, the rest of the text is masked as before, one
  value after the other.
- Fixed: a value Latet already knew, one of your terms or this machine's identity went out in clear
  when a tool's output wrote it in escapes where Latet does not read a JSON document value by value:
  `Niccolò Ferri` as `Niccol\u00f2 Ferri` in a code fence, in JSON lines or in a document held in a
  string, as bytes in a log (`\xc3\xb2`) or in a path git quotes (`\303\262`), encoded in a URL
  (`mario.rossi%40acme.it`, `Mario%20Rossi`, `Mario+Rossi` in a query or a form), or as an HTML
  character reference (`Niccol&#242;`). Latet now also reads what such escapes stand for, and masks
  such a value; where an escape writes a character, personal data and the values of your recognizers
  are found so too, so an address written `luca.neri%40acme.it` is masked the first time. The value is
  kept exactly as it is written, with a fake of its own written in the same escapes where they are part
  of the text (a link stays a well-formed link), and the agent gets the value back exactly as it was
  written: a link it follows, a line it edits, a quoted string, byte for byte. Where the model writes the
  fake as it reads (`Paolo Fontana` for `Paolo%20Fontana`), the agent gets the value as it reads.

## 0.9.8 (2026-10-24)

- Prime Agent goes through Latet: give its built-in Anthropic, OpenAI and OpenRouter providers
  Latet's address in `~/.prime/agent/models.json`, and its requests are masked with an API key;
  signed in with a Claude plan, its requests are checked and stopped as Claude Code's. See
  [GitHub Copilot, JetBrains and more](../agents/other-tools/#prime-agent).
- Fixed: a term or a field rule given a type your policies let through (`allow`) left what it found
  in clear, and the change applied at once, even when an agent made it. With URLs let through, a
  field rule `{name: password, type: URL}` sent passwords in clear, and a client's term retyped `URL`
  sent the client's name. Such a change now lowers protection and waits for your approval, also in a
  project whose own policy lets the type through; an import holds such a term or field rule back.
- Fixed: a repository's `latet.yaml`, which may only add protection, could leave values in clear in
  that repository: a recognizer of its own with `policy: allow` and a field rule for `password` of
  its type sent every password in clear, and nothing waited for anyone. A project file now sets
  aside a recognizer that lets what it finds through, and a recognizer, a term or a field rule of a
  type left in clear there by your policies, each with a notice saying where to put it instead (your
  own settings for the project); the dashboard does not write a new one into the file, and `latet
  rules add --repo` refuses such a recognizer. A term typed `EMAIL` set aside so, where e-mail
  addresses are let through and not detected, no longer masks its domain elsewhere in the text. A
  project file's policy is weighed against the one in force too: it can no longer turn a
  recognizer's own `redact` into `mask`. A project file and your own settings no longer loosen each
  other: for a column, the stricter of your rule and the file's applies (redacted, then masked, then
  in clear), yours when they are as strict; of the file's recognizer and one of yours with the same
  name or type, global or for the folder, both apply, the file's under a name or a type of its own
  (`badge-repo`, `BADGE_REPO`), of one type both types at the stricter of the two policies, and the
  project's page says so; and the file's term of a value of yours adds forms to yours, never takes
  one away. Before, the first recognizer of a name or a type was the only one in use: a file's
  recognizer named as one of yours put yours out of use (a badge you redact, in clear), and one of
  yours put the team's out, with the forms only it found. A team's file no longer silences a
  recognizer of yours, so your settings apply as written there (a recognizer of yours whose type
  you let through finds its values in clear, where a team's file happened to keep it out of use);
  nor does a global entry of yours that is turned off silence the team's recognizer of its name. See
  [Projects](../concepts/projects/).
- Changed: a recognizer renamed, given a stricter policy of its own, or retyped between two types
  with no policy of their own no longer waits for your approval: it finds the same values, at a
  policy as strict. One retyped waits when it loosens the policy of a type whose values something
  else finds, said as that type's policy: a type a term or a field rule uses, one `policies` names,
  or one Latet's own detectors give (strict data mode's `DATA`, the name detector's `ZIPCODE`, the
  local reviewer's `SECRET`, `ORG`, `HEALTH` and the others), as in `policy for DATA: from mask to
  allow`; any other type it loosens is said as a recognizer changed, as before (the vault finds
  remembered values again under the type they were found as). So do one turned off, one finding
  fewer values, one removed, and one added whose type your policies let through.
- Fixed: for a column a project's `latet.yaml` masks, the columns list of an exchange advised
  choosing *This project*, which changes nothing there (the file's rule holds, being stricter), and
  counted a rule of the file set aside for its type. It now says the file keeps the column masked.
- Fixed: taking away an entry of `policies` that held a recognizer's own `policy: allow` back let
  what the recognizer finds through, and nothing waited for you. It is now said as the policy the
  type ends up with (`policy for BADGE: from mask to allow`), and waits for your approval.

## 0.9.7 (2026-10-23)

- `latet doctor`, `latet agents status` and the dashboard no longer say that OpenCode's ChatGPT sign-in is planned for
  v1.1: it is on the [roadmap](../roadmap/), as the OpenCode guide says.
- Four tests that failed now and then no longer do: the installer's PowerShell tests read the shell's own modules
  alone (GitHub's Windows runner analysed hundreds of others first, past the time a test waits), the test of a helper
  that never answers is a timing test, the parallel runner's timeout test gives pytest the time to start, and the test
  of one identity restoring many answers leans on the steps it counts, its clock allowing a second.

## 0.9.6 (2026-10-23)

- `latet copilot` starts GitHub Copilot CLI through Latet with a provider of your own
  (`COPILOT_PROVIDER_TYPE`, `COPILOT_PROVIDER_API_KEY`, `COPILOT_MODEL`): it points
  `COPILOT_PROVIDER_BASE_URL` at Latet for that session, OpenAI's, Anthropic's and OpenRouter's to
  Latet's own routes and another address to one of your destinations. Signed in with GitHub, on a
  Copilot plan's models, Copilot CLI sends to GitHub's Copilot service, which Latet cannot go in front
  of: `latet copilot` says so and starts nothing, where `latet run copilot` started it unprotected.
  The Copilot CLI guide shows it in PowerShell too. See
  [other tools](../agents/other-tools/#github-copilot-cli).

## 0.9.5 (2026-10-23)

- Fixed: on Windows, `latet server install` refused the folder it installs to, `C:\ProgramData\Latet`, on
  every stock Windows ("The service directory has an unsafe ancestor"). Windows lets every account add files
  to `C:\ProgramData`, which deletes, renames or replaces nothing in it: Latet now accepts that, and still
  refuses a parent folder whose contents others may delete, rename or take over.
- Fixed: on Windows, `latet server install` found `C:\ProgramData` through the environment it ran in, so an
  installer run with `SystemDrive` changed found no service folder, or another one. It now reads it from the
  registry, on the drive Windows runs from.
- Fixed: a date, a time or a number that cannot exist (`2024-13-45`, an offset of a whole day, a number of
  5,000 digits) in `config.yaml`, a server's settings, a rules file or a backup stopped Latet with a Python
  traceback. It is now said as a mistake in the YAML, with its line and column, never quoted.
- Two server tests of how long the event loop waits allow a quarter of a second, which a busy computer needs,
  well under the six tenths the loop waited before the work moved off it, and a test of the dashboard's vault
  pages no longer depends on Windows's clock, which moves in steps of about 16 ms.

## 0.9.4 (2026-10-23)

- Hermes Agent signed in with ChatGPT goes through Latet, at the address Codex uses:
  `HERMES_CODEX_BASE_URL` in Hermes's `.env`. See
  [Hermes Agent](../agents/autonomous-agents/).
- Fixed: an answer that named no Content-Type went back to the agent unrestored. ChatGPT's Codex
  backend answers so a request that streams and accepts JSON, as Hermes Agent's do, and Hermes read
  the surrogates in place of the real values. Such an answer to a request that streams is now read as a
  stream: restored, and shown in the dashboard.

## 0.9.3 (2026-10-22)

- Fixed: on Ubuntu, Debian and Fedora, `latet doctor` warned every person that `~/.local` and
  `~/.local/share` can be changed by their group, as those systems make them (mode 0775). The group
  there holds the person alone, so nobody else can change them: Latet no longer warns when a folder's
  group is the person's own and nobody else is in it.
- OpenCode Desktop counts as OpenCode: `latet agents status`, `latet doctor` and
  `latet global-install` said it was not installed when the `opencode` command was not there, though
  the app reads the same configuration and `latet agents apply opencode` routes it. The OpenCode guide
  says so.
- CI installs Latet on computers with neither uv nor Python (Ubuntu and Debian in clean containers,
  macOS and Windows with the system's own folders alone), as a person meets the installer there.

## 0.9.2 (2026-10-22)

- Fixed: on Windows, `latet upgrade` ran uv from the Latet it was replacing, and Windows replaces no
  file of a program that runs: uv could not remove that Latet's folder, and left it unable to start
  (`No module named 'latet'`). It now installs the release in a window of its own once the command
  has ended, then starts Latet again, and the window says how it went. A Latet 0.9.0 or 0.9.1 on
  Windows upgrades by running the installer again.
- Fixed: on Windows, Python 3.12's ssl could end the reading of a server's certificate that came too
  slowly with an error about TLS that said nothing useful; it now says the server did not show its
  certificate in time.

## 0.9.1 (2026-10-22)

Fixes found by the first runs of CI on GitHub's Linux, macOS and Windows runners.

- Fixed: the installers and `latet upgrade` took the newest Python uv found or could download, and on
  one newer than Latet's dependencies have wheels for (3.15 on GitHub's macOS runner) google-re2 had
  to be built, and could not be: the install stopped. They ask for Python 3.12 or 3.13, the versions
  Latet is tested on, and uv fetches one where there is none.
- Fixed: on Windows, whose clock moves in steps of about 16 ms, a document or an image given no time
  left to be read was read all the same: a deadline is now reached at its own instant.
- Fixed: on a Latet server, a request that came just as another had waited in vain for a name to
  resolve could wait for that same lookup, and be refused too; a lookup a request has waited out is
  now joined by no later one, and the next request asks the name server anew.
- On a Latet server, the administration log reads an entry's details 64 levels deep at most on every
  computer, as its responses encode them: deeper, the entry is one that does not hold, wherever the
  server runs.

## 0.9.0 (2026-10-22)

The first release, its changes listed by milestone, newest first.

### Found in real use

- Fixed: a name between quotes, as Node's `console.table` prints a string, kept one quote in its
  fake (`Marta Galli'`). A name the local model finds never begins or ends with a quote or an
  apostrophe.
- Fixed: the output of a command you run with `!` in Claude Code was read as one of your prompts. It
  is masked as the Bash tool's output, its tables in strict data mode included.
- Latet's own name is never masked: whatever finds it (a term, a value in the vault, the local
  reviewer) leaves it in clear.
- Strict data mode reads a table drawn with box characters (Node's `console.table`, psql's unicode
  style) as a table, each value under its column, and reads its cells for secret names as any line.
- Start at login on macOS no longer starts the daemon again every 10 seconds.

### More agents and tools

- **More tools, each set up with a setting of its own.** GitHub Copilot in VS Code and the Copilot
  CLI, JetBrains' Junie CLI, Qwen Code, Crush, and the CLIs of Cline, Kilo Code and Continue go
  through Latet's gateway, each tested for real on every API it speaks. The guide covers JetBrains AI
  Assistant, Zed, Android Studio and Claude Desktop on a gateway too, and lists the tools Latet
  cannot protect. See [GitHub Copilot, JetBrains, Zed and other tools](../agents/other-tools/).
- **Hermes Agent, OpenClaw, Goose and OpenHands are tested for real**, each set up as its guide
  says. The guide now gives Goose its provider and model (`GOOSE_PROVIDER`, `GOOSE_MODEL`), without
  which it asks for `goose configure`, and Hermes its folder on Windows, `%LOCALAPPDATA%\hermes`.
  See [Hermes Agent, OpenClaw and other agents](../agents/autonomous-agents/).
- **LangGraph, AutoGen and CrewAI are tested for real** through Latet, as LangChain is, each set up as
  [Scripts and SDKs](../agents/openai-compatible/) says; the page says too that a
  tool an agent calls itself, such as a web search API, gets the real values.
- **Which tools stay protected, and how**: the quickstart says which tools `latet global-install`
  sets up, which keep Latet's address in their own settings, and which take it from the environment
  for each command; Gemini CLI is not available in global mode.
- **Qwen Code's Anthropic provider is masked.** It sends Claude Code's user agent, and Latet took
  its requests for Claude Code's: it only checked them, and stopped every one that carried a secret.
  Latet now knows Claude Code by its session id and its attribution block.

### Google's Gemini API

- Gemini CLI, with an API key or Vertex AI, goes through Latet with `latet gemini` (or `latet run
  gemini`): its requests are masked and its answers restored, streamed or not. Signed in with
  Google, it goes to an endpoint Latet does not read, and `latet gemini` does not start it. See
  [Gemini CLI and Google GenAI](../agents/gemini/).
- The gateway reads Google's Gemini API on `/gemini` and Gemini on Vertex AI on `/vertex`, with a
  project or in express mode: generating, counting tokens, embeddings and creating a cache. Any
  other request with a body on these routes (the Interactions API, the Batch API, file uploads,
  image generation) is refused rather than sent unmasked, and a WebSocket of the Live API is closed
  before anything goes through. The API key reaches Google as it was sent
  and is never recorded, a debug capture included.
- `latet run` and `latet env` also set `GOOGLE_GEMINI_BASE_URL` and `GOOGLE_VERTEX_BASE_URL`, which
  Google's GenAI SDKs read. The dashboard names Gemini CLI and shows Gemini's answers; `latet
  doctor` and **Protected agents** know Gemini CLI.
- `gemini` is one of Latet's own routes: a destination cannot take that name.

### Strict data mode for files and web addresses

- `data_files` names the files strict data mode covers when the agent reads them (`*.json`,
  `exports/**`, `.env*`), and `data_hosts` the web addresses (`*.salesforce.com`, which covers
  `salesforce.com` too), globally, in your settings for a project, and in a project's `latet.yaml`,
  which may add them. A file's values are found by its format (JSON, tables, `.env` and properties,
  YAML; a markdown file a pattern names, its tables only) and replaced where they are, so the file
  keeps its lines and its keys; what an edit or a write of that file shows back is masked as the
  file is. See [Production data](../concepts/production-data/).
- The dashboard sets them under **Rules** → **Protection** → **Production data**, beside the tools
  and MCP servers that count as data. An exchange keeps the file each tool output came from, masked
  as the request carried it, and a web address by its scheme and host alone, so forgetting a value
  removes it there too.

### The dashboard

- **The documentation from every part of the dashboard.** Each page has *Documentation* at its top
  right, each section of **Rules** and each rule's panel a *?*, and each notice that says what
  happened a *Why*: each opens the section that explains it, in the dashboard's language, in a new
  tab. What opens is the documentation of the version installed, which Latet serves itself at
  `/_latet/docs/`, so it works offline and asks nothing of another host; the wheel and the container
  image carry it (about 13 MB more). An install without it opens docs.latet.ai. See the
  [Dashboard guide](../dashboard/).
- **The rules as tables.** Every list under **Rules** has a tab and a table of its own (terms,
  recognizers, the values and patterns never masked, policies), with search, filters, pages and a
  selection turned on, off or deleted at once; the search at the top of the page finds rows in every
  tab. A row opens in a side panel, a full-screen window on a phone, where it is edited, tried and
  saved by itself, and leaving with an edit not saved asks first. The terms and the values never
  masked are imported and exported as CSV, the recognizers as a rules file. In a project each table
  shows every rule that applies there and where it comes from (the global rules, your settings for
  the project, the project's `latet.yaml`), and *Save to* says where a new one goes.
- **The Playground masks when you ask**, with *Mask text* or Ctrl+Enter, never as you type. It offers
  the four kinds of text that mask differently (a prompt, an attachment, a tool's output, the agent's
  instructions) and tries a text as another profile would mask it, your settings left as they are.
- **The texts waiting in the Live Reviewer follow your rules.** A value marked *Not sensitive*,
  masked in another text, or a setting changed shows in the texts still waiting at once, in every
  dashboard open and on every instance of a server; a text you approve leaves masked with the rules
  of now.
- The vault comes in pages of fifty values, newest first, with page links under the table; the page
  is in the address, and a new search or filter starts from the first.
- The Integrations page is **Protected agents**, and a line above its table says what Yes and No mean
  under *Through Latet*.

### Latet on a server

- One server over HTTPS for people and API keys, with separate spaces, each with its own settings
  and rules, and the settings the server shares with every space (its destinations, the shared
  local reviewer, text recognition, history and retention), backed by PostgreSQL and Valkey across
  multiple instances. See [server setup and connection](../getting-started/server/).
- Administration from a person's own terminal with `latet server`: people, API keys and their
  rules, the shared settings, administration tokens and the log. Host commands initialize, migrate
  and run the server.
- Rules set for everyone, which nobody can lower, are planned for the Enterprise Edition: without
  `--key`, `latet server config` refuses a protection rule. A team shares its rules by hand, with a
  rules file exported from one place (`latet rules export`, or **Export rules** in the dashboard)
  and imported in each (`latet rules import`, or **Import rules**); an API key's with
  `latet server rules --key KEY import FILE`; on computers not connected to a server, a project's
  `latet.yaml`. The dashboard's **Rules** page shows a person's own rules, and **Protected agents**
  marks the destinations set for everyone.
- A Compose server profile with two instances and Caddy, plus systemd and Windows service
  installation plans. Authenticated metrics use a separate listener; the Compose setup
  scrapes inside each instance. See [Server operations](../concepts/server-operations/).
- Connected `status`, `doctor` and `dashboard`, explicit `identity send`, and refusal
  of local settings mutations while connected. The connected Claude helper supports Windows
  terminals; a server checks the descriptions, schemas and examples of Claude Code's tools.
  This does not extend compatibility to every agent surface.
- Each computer gets a computer key with its token. The token Claude Code holds opens the plugin's
  bridge and the space's proxy, never the dashboard, and never lowers the person's protection; the key
  stays in the credential store, and `latet dashboard` and `latet identity send` refuse to run inside an
  agent on a connected computer. See
  [Latet on a server](../concepts/server/).

### The tutorial

- `latet tutorial` shows Latet at work in your browser, in about 30 minutes, before you point a
  real agent at it: a pretend agent sends its requests to a pretend model through the real Latet,
  with invented data. Nothing leaves your computer. See the [Tutorial](../getting-started/tutorial/).
- Nine chapters, each shown in the dashboard's own views: a key and a person's details masked, your
  own terms, a value masked for nothing, a request stopped and how to go on, the Live Reviewer, an
  agent lowering your rules, production data, the local reviewer, and screenshots.
  `latet tutorial terms` opens one, and `--list` prints them with the ones you finished.
- In the local reviewer's chapter, the reviewer is the Tutorial Reviewer, simulated: no model of
  yours is needed. The screenshots chapter reads its screenshot with your own text recognition
  models, and until they are installed (`latet ocr install`) the menu says so in place of Start.
- It runs in a sandbox: its own settings, vault and history in a temporary folder, deleted when you
  end it (*End the tutorial*, or Ctrl+C), and its own server on `127.0.0.1`. Your daemon, settings,
  vault and dashboard sign-in are not touched; `tutorial.json`, in your data folder, keeps the
  chapters you finished.
- The installers end by suggesting it, before your agent, and so do the README and the Quickstart.

### Strict data mode with the max profile

- The `max` profile turns strict data mode on: every value of the tables, JSON and `key=value`
  pairs a tool prints is masked. `data: normal` turns it off there, `data: strict` turns it on with
  the other profiles, and left out, `data` follows the profile, in a project too. Turning it off
  where it is on, by `data: normal` or by leaving `max`, waits for your approval like any change
  that lowers protection.
- A `config.yaml` saved by an earlier Latet says `data: normal` even if you never chose it, and a
  value you set wins over the profile: `latet config set data --unset`, or *As the profile* on
  the dashboard's **Rules** page, lets the profile decide.

### Installed from GitHub

- The installers install the latest release from GitHub, with local name detection and text in
  images (without them where they cannot be installed, and saying so at the end); their models are
  still downloaded only when you ask. `LATET_SOURCE` installs what it names instead. The same
  release is also on PyPI, as `latet`.
- `latet upgrade` installs the latest release the same way. A Latet installed without name
  detection or text in images gets them with it, and the commands that need them say so. One that
  has them never loses them: where the new release cannot have them, it is left as it was.
- Where GitHub's API does not answer (it takes 60 requests an hour from one address), both read the
  page of the latest release instead. A lookup that fails says why (what GitHub answered, or that it
  could not be reached), where the releases are, and how to install one by hand with
  `LATET_SOURCE`: see [Troubleshooting](../troubleshooting/).
- Names and images are the recommended setup from day one: the installers end by naming
  `latet ner install` and `latet ocr install`, and the installation pages say why.
- Fixed: in Windows PowerShell 5.1, the Windows installer stopped halfway when a command it runs
  quietly wrote to its error output, such as `uv tool update-shell` when its folder is already on
  `PATH`.

### Strict data mode, guided

- In an exchange, under a tool's output strict data mode masked, the dashboard proposes the columns
  that could go in clear (ids, dates of events, states, counts) and the ones to keep masked, each
  with its reason; one click keeps the chosen ones in clear, in the project or everywhere. A column is
  proposed in clear only when its name says what it holds and its values hold no personal data. See
  [Choosing the columns to keep in clear](../concepts/production-data/).
- The local reviewer gives its opinion on each column when you ask. Nothing applies by itself.
- While strict data mode is off for an exchange, a line says when one of the ten most recent tool
  outputs of its request holds a table, JSON or `key=value` pairs and comes from a tool strict data
  mode covers, with a link to where the mode is set for it: your settings for its project when they
  set `data`, else the global rules. The columns of a tool's output say whether strict data mode
  covers its tool (`applies`), and an exchange keeps the tool of each tool output it records.
- Field rules take a name as written, but for `*`: `?` and brackets are no longer wildcards, so a
  JSON path with two `[]`, such as `orders[].items[].sku`, now matches. A rule that used `?` or
  `[...]` as a wildcard needs a `*` instead.
- A column kept in clear from the dashboard goes first among your field rules, so a broader rule
  such as `note_*` no longer masks it again.

### Company endpoints

- Claude Code and Codex through your company's gateway, Amazon Bedrock, Google Vertex, Microsoft
  Foundry or Azure OpenAI, with Latet in front: `latet claude`, `latet codex` and
  `latet global-install` read the route from the agent's own settings, keep the company's address
  as a destination (`upstreams`) and go in front of it. See
  [Company endpoints](../agents/company-endpoints/).
- Amazon Bedrock with your AWS login: Latet signs each request for Amazon with your AWS profile,
  credentials in memory only. With a Bedrock API key, the key passes as it is.
- Bedrock's public address written out in your settings is signed by Latet too. A VPC endpoint or a
  FIPS address is refused, with its reason: use a Bedrock API key or your company's gateway.
- The AWS credentials of a `latet claude` session end with the session, even when it is killed,
  and at their own expiry.
- The AWS CLI is found in `~/.local/bin` and `/snap/bin` too; when there is none, `latet doctor`
  says where it looked.
- Google Vertex: each request goes to the address of the location it names.
- `latet codex` routes Codex's own providers (Azure OpenAI, a company gateway) too, the profile's
  you name included, and `global-install` changes each in the file that writes it: before, only
  OpenAI's address moved, and a provider of your own went straight to its address.
- A Codex older than 0.115 reads only `OPENAI_BASE_URL`: `latet codex` hands it Latet's address
  there, and does not start it when it has providers of its own. `agents apply codex` and
  `global-install` leave such a Codex as it is, and say why.
- Another OpenAI-compatible provider (DeepSeek, Mistral...) goes through Latet as a destination.
- `latet claude` passes its settings with Claude Code's `--settings`, which beat your settings and
  the project's: before, an address in your settings won over Latet's.
- `global-uninstall` gives back a company address it replaced, even if you edited the file since.
- An agent's company address is saved in `config.yaml` behind the daemon's back only when no daemon
  answers. A re-apply that is refused, by the daemon or because Latet can no longer go in front of
  the route, leaves the agent as it was, and `latet upgrade` goes on with the other agents.
- `global-install` with the daemon running keeps the settings you chose when it adds a destination.
- The Claude Code plugin stops prompts when a session's requests would go around Latet, and names
  the settings file that sends them elsewhere. A repository's settings never set where requests go,
  nor a proxy, even through Latet; when the check cannot be made, prompts stop too.
- Requests to Bedrock and Vertex are checked, never rewritten; one that is not Claude's messages is
  not sent.
- Moving or removing a destination outside the dashboard waits for your approval. A change waiting
  for you when an agent adds a destination is shown again, with the reasons it now has.
- The dashboard lists your destinations, and shows on each exchange where it went and whether Latet
  signed it. Removing one there takes away that one alone; one still in use stays. `latet doctor`
  and `latet agents status` show each agent's route.
- Fixed: the `x-latet-project` header, which names a folder of yours, reached the provider.
- Requests are forwarded with their path exactly as sent (an encoded `/` in a model ARN stays encoded).

### Screenshots and images

- The text in images is read on your machine and masked like any other text, and each value is
  covered on the image with its fake (a bar for a type set to `redact`); the answer gets the real
  values back. Optional: `latet ocr install` downloads PaddleOCR's PP-OCRv6 small models (about
  31 MB, Apache-2.0) once, at a pinned revision, checked by SHA-256; `latet global-install --ocr`
  too. See [Screenshots and images](../concepts/images/).
- Every agent: Claude's images, `data:` URLs in OpenAI Chat and Responses, Codex over HTTP and over
  its WebSocket, OpenAI's computer use screenshots.
- Claude Code: the images tools return (Read, MCP servers) are replaced by their masked copy; a
  screenshot you paste with values in it is taken out of the prompt, and Claude gets the path of a
  masked copy to open with Read. The final check covers images too.
- The same image sent again leaves the same, byte for byte, also after a restart, so the provider's
  prompt cache keeps working. An image that cannot be read is withheld, never sent as it was.
- `images: mask` sends only the images Latet read and masked; `ocr: off` stops reading them. Both
  in a project too. The max profile still sends no images; a project of yours can send them masked.
- The Live Reviewer shows an image with the boxes where its values are covered: drag a rectangle to
  cover more of it, or do not send it. Your decision is kept for that image.
- The local reviewer can be shown the images, only when you turn that on (`llm_review.images`, or a
  project's `review_images`), to find what text recognition missed: a value it sees and Latet
  cannot place withholds the image. `latet doctor` and *Try it* say when its model does not see
  images.
- The fakes on images are written in IBM Plex Sans, shipped with Latet (OFL-1.1): it has the
  accented letters, and its `O` and `0` differ.
- An IBAN or an Italian fiscal code read with a look-alike character (`O` for `0`) is put right by
  its check digits.
- The dashboard shows an exchange's images as they were sent (with `history: full`), whether text
  recognition is installed, and the three choices for images in **Rules**.
- `latet doctor` checks text recognition: the runtime, the models, and a sample read.
- Fixed: Codex signed in with ChatGPT, which talks over a WebSocket, sent images and documents even
  with `images: block` or the max profile.
- A request stopped by `images: block` or `images: mask` says so, in the agent's error and in the
  dashboard: before, it blamed the max profile.
- Fixed: the screenshot of a whole page, much taller than a screen (1280 by 12,288 pixels, say), or
  of several screens side by side, was read scaled down to 2,048 pixels on its long side. Its text
  shrank below what text recognition finds, and the image was sent as it came, with every value in
  it. Such an image is now read in overlapping parts, each at its own size, and its values are
  covered as on any screenshot; one so long for its width that it would take more than 16 parts is
  withheld. A 4K or 5K screen's screenshot, read at half its size or less, misread the small text of
  a screen at 100%: it is read in parts too, at two thirds of its size at least, as is any image
  larger than that.

### Milestone M4: hardening and release (done)

- A value the [local reviewer](../concepts/llm-review/) finds, or you mask in the
  [Live Reviewer](../concepts/live-review/), under a type set to `redact` is now kept: sealed in
  the vault, with a fake of its own that is never sent, so that Latet finds it again wherever it
  appears and redacts it there too. It is listed in the vault like any value Latet keeps, and if
  you set its type back to `mask`, that fake is the one sent. A value the detectors find under
  `redact`, your terms and recognizers included, is still not kept. See
  [Policies](../concepts/profiles/).
- Latvia joins the countries `id_regions` takes (`LV`; the `max` profile takes it too): a personal
  code (*personas kods*) is masked as it is usually written, `DDMMYY-NNNNN`, or `32NNNN-NNNNN` for
  the codes issued since July 2017, which hold no birth date. A code is confirmed by its check digit
  and, unless it starts with 32, by its birth date. Written as eleven digits, without the hyphen, it
  needs a keyword such as *personas kods* beside it. Its fake is a valid code of the same kind and
  layout. A person's VAT number, `LV` and the same eleven digits, was already found.
- Fakes follow the language of the original: an English name, user name or email address gets an
  English one, an Italian one an Italian one. An address keeps the shape of its country: after the
  street, its town becomes another town and a state or province code another code (`Springfield, IL`
  becomes `Exeter, AR`, where a family name took both places before).
- A request stopped because a value would leave in clear has that value marked in it, on its exchange
  page, as a masked value is: click it, and *Not sensitive* lets it through the next time. Values of one
  stop that overlap, such as a key found whole and in part, are one mark. The card on top says first to
  take the value out: a new conversation, with the agent pointed at the file or variable that holds
  it. *Not sensitive* is for a value that is no secret, such as a test card.
- An agent's error for a request Latet stopped names Latet once, and says that nothing was sent
  and where to see it: Codex over its WebSocket gets the same as an agent over HTTP.
- Fixed: a turn Latet stopped on Codex's WebSocket was not on the dashboard. It is now, as a
  request stopped over HTTP is: why it was stopped, and what it carried.
- Fixed: in JSON text, as an agent reads it in a file or a command's output, a value right after an
  escape (`\nGB82…`) was not found: an IBAN, a card number, a fiscal code, your terms and your user
  name left in clear, and an address was masked together with the escape's letter. They are masked
  now, the escape left as it was, and the final check finds them too.
- Fixed: a fake name, company or term at the start of a line of a file the model writes, with an
  agent that goes through Latet's gateway (Codex, OpenCode…), stayed in the file: it is restored now.
- Fixed: with strict data mode, a tool's output with hundreds of three-digit numbers, such as a
  query's ids, failed to mask and the request was stopped. A fake that has no free value of its shape
  left is a character longer.
- Fixed: with strict data mode, a line break or a tab written as an escape inside a value (JSON text
  in a command's output) was masked into letters. It stays as written: the model reads valid JSON.
- Fixed: a term of yours, your own name, or a value already masked that begins or ends with an
  accented letter (`Nicolò`, `Émile`, `Zoë`) was not found, and left in clear; and `Zoë` was found
  inside `Zoëlla`. Word edges are now read in every alphabet, so such values are masked as whole
  words.
- Fixed: in a tool's JSON output, a value Latet learnt from one key stayed in clear in the keys
  before it, such as an email address's domain or a password written again before its `password`
  key. An agent going through Latet's gateway sent it in clear, and in Claude Code the final check
  stopped the request every time the output was sent. It is masked in every key now, whatever
  their order.
- Fixed: a term with no letter or digit (`--`, `###`, `+`) stopped every request that held it, as
  its fake would have been itself. The dashboard, `latet config` and an import refuse such a term
  and say why; one written by hand in `config.yaml` or a `latet.yaml` is left out, and the **Rules**
  page and `latet config validate` point it out. A git author name of signs alone no longer masks
  those signs everywhere, the Live Reviewer refuses a selection of signs such as `__`, and a value
  of digits of another script (Arabic, full width) gets a fake of the same script.
- Fixed: any other value of signs alone failed the masking the same way. One the local reviewer
  reported, such as a `---` it took for a secret, stopped the request, or in a background review
  could keep what else it had found in that text from being masked; a recognizer that matched one,
  such as `-{3,}` (which passes the check against ordinary code), stopped every request with a
  Markdown rule line; and so did a `Bearer` credential of dashes or a JSON password `!!!!!!!!`. Such
  a value is now left as it is, whatever finds it, and `latet rules test` and *Try it* say why a
  recognizer leaves it.
- Fixed: half of an emoji, as an agent written in JavaScript can send when it cuts a tool's output
  at a fixed length, kept the request from being sent, and every later one of the conversation,
  which sends it again. Latet now reads such a half as `�` (U+FFFD), the character for one that
  cannot be read, and masks the text around it. Through Latet's gateway the provider is sent `�` in
  its place (Anthropic's API refuses the half as invalid JSON); Claude Code's own requests still
  leave as they are, and the plugin puts `�` in the texts it masks.
- Fixed: a text that left with a value in clear before Latet learnt that value, such as a domain
  named before any address at it, kept the value in clear wherever it came again: in a new tool
  output with the same value, and in the same output or text in another conversation. In Claude
  Code the final check stopped those requests, and an agent going through Latet's gateway sent
  the value in clear. It is masked there now; the conversation the text first left in sends it
  again as it left, so the provider's prompt cache still holds it.
- Fixed: when one request brought two new tool outputs and the second taught Latet a value, such
  as an address whose domain the first one named, or a password found by its key, the first
  output kept that value in clear. In Claude Code the final check stopped the request, and an
  agent going through Latet's gateway sent the value in clear. The new texts of a request are
  now masked again when a later one of them teaches Latet a value; a text the conversation sent
  before still leaves as it left.
- Fixed: the name of the field a value sat in, which can be a value itself (a JSON key that is an
  address, a column named after a person), was kept in clear beside the value's encrypted original:
  in the vault's record of the rule that found it, with strict data mode or a field named like a
  secret, and in the history's record of what stopped a request. Both keep the field's kind alone
  now (`strict`, `field-secret:password`), and what an exchange shows of each value still names its
  field. A vault and a history kept by an earlier Latet are corrected when Latet starts.
- Fixed: a fake could hold the value it stood for. A user name in a home path got a first name and
  two digits, so `emily` could become `emily59` and stay readable in the text the model gets; a
  computer named `host` got `host-` and six digits, which the final check found in every request
  that named it, and stopped. A fake drawn for a name, a company, a town, a domain or a host name is
  now never one of the original's words, never holds one and is never a part of one; a street made
  only of kept words gets another street; and the vault draws again any fake that holds its value,
  whatever made it. A fake made before that holds its value (`emily` and `emily59`) is drawn again
  when Latet starts, and kept in the vault in its place: the value is masked with the new fake from
  then on. Start a new conversation afterwards, since the one you have already carries the old
  fake.
- Fixed: with the [local reviewer](../concepts/llm-review/) on, a request stopped before the reviewer
  read a text (its server was off or slow, or its answer could not be trusted) sent that text on the
  agent's next try masked by the detectors alone, because the text was no longer new to Latet. The
  reviewer now reads it when the agent sends it again, and a text it already answered is not asked
  about again.
- Fixed: a change to `config.yaml` that lowered protection only in a project with stricter rules of
  its own applied without waiting for your approval. For example, a repository's `latet.yaml` asks
  for the `max` profile and an agent adds `include_private_ips: false` to `config.yaml`: that is the
  value the balanced profile has anyway, so nothing changed in your own rules and nothing was
  weighed, but private addresses were no longer masked in that repository. Latet now weighs such a
  change against every project it has seen, at every reload and every start, also when no
  conversation has reached the project since the daemon started: it keeps the folders of the last
  2,000 repositories it has seen with a `latet.yaml` of their own in `repositories.json`, in its
  data folder, and reads each `latet.yaml` again then, through a link too. A repository on a drive
  that is not connected stays in the list and is weighed again once the drive is back. A project it
  has never seen is weighed the first time it sees it, after a start that finds `config.yaml`
  changed. A rules import holds back what would lower protection in one. What lowers it waits on **Approvals** like any change that
  lowers protection: see [Agents and your settings](../concepts/agents-and-settings/).
- Fixed: a repository Latet had seen on a share that no longer answered, or on a drive gone
  without the system saying so, held every start and reload for as long as the system waited, with
  the daemon's settings locked meanwhile. The files are now read by a helper process that has 10
  seconds for all of them (2 for each) and its memory capped (on Windows and Linux; macOS enforces no
  such cap, and there the deadlines alone bound it), and is ended past its time; only when the change
  could lower protection in a repository, never for the port or the history. A repository that
  cannot be read in time, or not at all for now, is never taken for one with nothing in it: a change
  that could lower its protection neither applies nor waits until it can be read (the reload says
  so), and a start that cannot weigh `config.yaml` runs the settings you approved last. What a file
  holds never makes it unreadable: a value JSON cannot hold is left out with a notice, and a file of
  more YAML than a project file holds is not valid: nothing in it applies. `latet repositories`
  lists the repositories remembered with their state, and `latet repositories forget <folder>`, at
  your own terminal and once you confirm, takes one out of the list. A start reads each file once,
  where it read them twice.
- Fixed: a conversation in a repository read its `latet.yaml` whole, however large, and could wait on
  a pipe in its place. It is read as the repositories Latet remembers are: a regular file of 256 KB
  at most, never waiting on a pipe, through a link too. The dashboard's editor never saves over a
  `latet.yaml` it could not read (one too large, not a regular file, or refused): it says so.
- Fixed: `latet rules import` said *Added* for what then waited for your approval. It now says what
  it *would add*, then what the daemon's reload did: applied, waiting for you, or not known when the
  daemon did not answer (exit code `1`). With `--all` the import is one change, which waits whole.
- Fixed: a provider's answer that sends the request elsewhere (301, 302, 303, 307, 308, or any other
  3xx naming a `Location`) was passed to the agent, which could follow it and send its request,
  unmasked, straight to the address it names, past Latet; and the WebSocket Latet opens to a
  provider followed such a redirect itself. Latet follows none now, over HTTP, in a stream and at a
  WebSocket's handshake, and answers the agent `502` with an error that says the provider answered
  with a redirect, with no address in it. A provider that has moved needs its new address in your
  [destinations](../agents/company-endpoints/).
- Fixed: a term of a million letters could not be compiled, so the daemon did not start and a
  reload failed. A term holds at most 8,192 characters now. The dashboard, `latet config` and an
  import refuse a longer one, naming where it is and never the term; one written by hand in
  `config.yaml`, or in a project's `latet.yaml`, is left out with a notice (`latet reload`, the
  daemon's log and `latet config validate` say which entry, and the project's page says so), and the
  rest applies. See [Your own terms](../concepts/detection/).
- Fixed: a `config.yaml` with an allow pattern that RE2 cannot compile (a look-ahead, a
  back-reference, a missing parenthesis) kept the daemon from starting and a reload from applying.
  The pattern is left out now, so that more is masked, and a notice names its place in the log and
  in the answer of `latet reload`; the rest of the file applies. A save still refuses such a
  pattern. A setting Latet refuses is named by its place (`retention_days`, `upstreams.1.url`), and
  the message no longer quotes the value it was given, which can be a term or an address of yours.
  `latet reload` also says when the daemon refused the file, where it said that no daemon was
  running.
- Fixed: a JSON document that gave a key twice, in a tool's output or in a request, such as
  `{"token": "ghp_…", "token": "redacted"}`, was read with its last copy, and when nothing in it was
  masked it was sent as it came, with the first copy, which Latet never read. It is now sent written
  anew from what Latet read; a request that Latet only checks, such as Claude Code's, is stopped
  when its own body gives a key twice. See [What is protected](../concepts/protection-scope/).
- Fixed: a request Latet's gateway rewrote, for Codex, OpenCode or a client with an API key, left
  without the final check that reads Claude Code's requests. Masking reads the values of a JSON
  document and not its keys, so an email address, a phone number or a secret that was the key of a
  tool's output left in clear. The final check now reads the texts of a rewritten request or a
  WebSocket turn before it leaves, and stops one that would let such a value out, saying why; a text
  the conversation sent before still leaves as it left.
- Fixed: the keys of a JSON document, such as a tool's output, were left as they came: an email
  address, a phone number, a secret, a name or one of your terms written as a key left in clear, or,
  with the final check, stopped the request and every later one of its conversation. Keys are now
  masked as values are, by the same detectors and with the same fake, through Latet's gateway as in
  Claude Code's tool outputs, and a key the model writes with a fake in it is restored for the agent,
  in its tool calls too. A field rule and strict data mode still find a value by its key as it came,
  and the dashboard names a field under a masked key by the key itself, so that keeping it in clear
  makes a rule that matches it. A fake drawn for a key is none of the other keys of its object, and
  two keys that would be one once restored for the agent are left as the model wrote them. See
  [What is protected](../concepts/protection-scope/).
- Fixed: in Claude Code, the final check stopped a request for values that leave in clear on
  purpose: one of a type whose policy is `allow`, your term or user name inside a fake drawn for
  someone else (`Daniel Jordan` beside the term `Jordan`), and a password the model wrote, such as
  `TEST_PASSWORD = "hunter2"` in a test, which stopped every later request of the conversation too,
  all the more once Claude Code's answer to the edit showed it again and Latet learnt it. None of
  them stops it now. What the model wrote passes when it is exactly what it wrote, which Latet knows,
  until the daemon restarts, from the answers it passed on and from the tool calls the plugin had
  restored; a value of yours in the same place still stops the request. On a route Latet only checks, a client other than Claude
  Code (a subscription's sign-in, Bedrock, Vertex) has every text it sends checked as its own, the
  assistant turns it writes too, and its tools' descriptions, parameters and examples.
- Through Latet's gateway, the tools' descriptions, the schemas of their parameters and the examples
  of their input are masked like the conversation, where they were forwarded as they were; so are a
  completions prompt given as a list and its suffix, the variables of a Responses prompt, a
  WebSocket turn whose request is under `response`, what each command of a shell call printed, the
  reason given for an approval, tools given as an input item or added to an Anthropic conversation
  as it goes, a predicted output, the schema of a structured output (Anthropic's too), a refusal the
  model wrote, the input of a custom tool's call in chat completions, and what a request says of
  whom it is for (`user`, `safety_identifier`, `metadata`). A tool's name is sent as it is: the model
  calls the tool by it. Where Latet only checks a request, as Claude Code's, the final check reads
  `metadata` and the schema of a structured output too.
- In the `max` profile, the local name model reads the texts and keys of a JSON tool output at once,
  each as it reads it alone: a thousand new values take seconds, where they took minutes and ran past
  the time Claude Code gives the plugin. An output it cannot read within five seconds is withheld,
  with a note telling the model to ask for fewer rows or fields. See
  [Production data](../concepts/production-data/).
- Fixed: a value the [local reviewer](../concepts/llm-review/) found that masking could not place,
  such as an amount also written as a JSON number, stopped the request the first time and left in
  clear when the agent sent it again, since the reviewer's answer was then not applied. It is applied
  again to a text that has not left, so the request stops each time; in Claude Code, such a tool
  output is withheld.
- Fixed: a term made to match fewer forms, with `case_sensitive` or `whole_word` turned on, applied
  without waiting for your approval. An agent could rewrite `Acme Corp` in `config.yaml` to match
  its own case alone and run `latet reload`, and `ACME CORP` then left in clear. Such a change now
  waits on **Approvals** like any change that lowers protection, and says how many terms match fewer
  forms.
- Fixed: a user name written the older way in `config.yaml` (`identity: {username: emily}`) was
  dropped by any save of the dashboard's **Rules** page, so that, with your full name set,
  `/home/emily/` left in clear; and a change that dropped it applied without waiting for you. A save
  now keeps it, moved into `usernames`, and a change that drops it waits for your approval.
- Fixed: the dashboard's *Import rules* applied at once what it counted as protection added, even
  where it lowered the rules of a repository with a stricter `latet.yaml` of its own: a list of
  personal-data types written out at the top is used as it is in a repository at the `max` profile,
  which detects every country's ID numbers, and detects fewer there. It now weighs what it adds in
  every repository Latet has seen, as a reload does, and holds back what would lower one.
- The **Rules** page refuses a term longer than 8,192 characters as you add it, as it refuses one
  of signs alone, and says why in your language, where the refusal came back from the daemon in
  English when you saved.
- A value longer than 16,384 characters, such as a whole JSON string with strict data mode or a very
  long secret, is now redacted whatever its type's policy (unless that type is let through), as a
  type set to `redact` is: it is not kept in the vault, so the answer does not get it back. Kept, it
  made the vault and its detectors grow by tens of bytes for each of its characters. A private key
  of RSA 16,384 bits, a certificate or a token is shorter, and keeps its fake.
- The [local reviewer](../concepts/llm-review/) reads a long text in pieces of 16,384 characters at
  most (`llm_review.chunk_chars`, which took up to 60,000): a value it finds in a piece is then never
  longer than a value Latet keeps, so it is always kept and found again. A larger setting is read as
  16,384.
- The installers only install: your agents' settings change only when you run `latet
  global-install`, which shows everything it would change and asks once (`--yes` for an agent or a
  script, once you agreed). `latet global-uninstall` takes it all away. This machine's identity
  is detected each time Latet starts, so a new git email is masked with no step of yours.
- [Export and import](../concepts/export-import/): `latet rules export` and `import` (and the
  dashboard's *Export rules* and *Import rules*) give a colleague your rules in a YAML file; an
  import adds protection at once, and what would lower it only when asked for, and approved.
  `latet backup` and `latet restore` move your installation to another machine in one file
  encrypted with a passphrase, the vault and its key with `--vault`: the same fakes there.
- What lowers protection is caught in more places: a recognizer changed under the same name, one
  that lets what it finds through (`policy: allow`), a field rule kept in clear. Settings files with
  YAML aliases are refused, and config.yaml is written whole or not at all.
- [Your guidance](../concepts/llm-review/) for the local reviewer: a text of yours
  after Latet's own instructions, globally and for each project, in the dashboard or with
  `latet llm guidance`. The dashboard shows Latet's instructions read-only, exactly as the daemon
  sends them (`latet llm prompt` prints them), and *Try it* reads a text of yours. A repository
  file cannot set it, and a change an agent makes waits for your approval, shown before and after.
- Strict data mode leaves web search results and pages alone (`WebSearch`, `WebFetch`), as it
  leaves files: they are public content, and every title and address masked left the model nothing
  to read or cite. The other detectors still apply to them; `data_tools` can name them to cover them.
- A tool outside your machine never works on a stand-in. In Claude Code, a WebSearch, WebFetch or
  claude.ai connector call with a masked value in it is stopped before it runs (it would search for
  someone else, or write to an address that does not exist), and the model asks you; *Not sensitive*
  lets the value go out. For gateway agents, a tool the provider ran with a stand-in is flagged in
  the dashboard. A blocked request now says why in plain words, auto mode's check included: Claude
  Code refuses the action when Latet keeps the review local, it does not ask you.
- [Agents and your settings](../concepts/agents-and-settings/): `latet config get`, `set`, `add`
  and `remove`, and `llms-config.md` for agents. A change that lowers protection waits for your
  approval in the dashboard, whoever makes it: an agent's command, `config.yaml` edited by hand, or
  a file found changed at start (the daemon runs with what you approved until then). `latet global-uninstall`,
  `agents revert` and `service uninstall` refuse to run in an agent. Hermes Agent, Goose and OpenClaw
  are recognised as agents.
- **Approvals** shows one project's queue at a time.
- The local reviewer on another machine over https with a self-signed certificate, trusted by its
  fingerprint (`latet llm trust`, or *Show its certificate* in the dashboard): only that
  certificate is accepted. Over http on your local network, the dashboard, `latet doctor` and the
  log warn that the texts cross it unencrypted. The [security page](../security/) says why your
  agents reach the daemon over plain http on 127.0.0.1.
- `latet start` waits for a slow first start after an install, and says why one failed.
- The [Live Reviewer](../concepts/live-review/): every new text waits for your approval in the
  dashboard before it leaves. You approve it, mask more in it, or stop it; you can only add
  masking. In Claude Code it happens in the plugin's masking step, for the other agents in the
  daemon. `latet status` and `latet doctor` say whether a dashboard is open to approve.
- Smaller things.
  - *Always mask* and *Not sensitive* apply to an exchange's project or everywhere; in a project the
    project comes first.
  - **Live**'s notice of values found after sending links to the session's latest exchange.
  - A person's name of three letters (*Ugo*) found once is masked again wherever it appears, as
    written.
  - Your git author's company domain is masked wherever it appears, not only next to an address.
    It counts as part of your git author for Claude Code's auto mode reviewer.
  - `latet run claude`, `codex` and `opencode` are `latet claude`, `codex` and `opencode`. A
    missing agent is named, and the daemon is not started for it.
- The local reviewer on another machine of yours, once you confirm it (`remote: true`), over https
  outside your local network; its API key saved from the dashboard or with `latet llm key`, in
  the operating system's credential store.
- The dashboard: the sections of **Rules** in tabs, with a dot on a tab that has unsaved changes and
  a search across every tab; **Approvals** in two tabs, *Texts* and *Settings*, each with the number
  waiting, one text at a time in a window narrower than 1100 px, and keyboard shortcuts, off until
  you turn them on (Enter no longer approves); a text decided only once it has shown for 0.4
  seconds, so that a double click on *Approve* does not approve the next one unseen, and the
  keyboard focus on the next text after a decision; and Latet's own mark.
- A conversation that began before Latet was on, and so holds values in clear in its history, is
  named as such: Claude Code's message asks for a new conversation (`/clear`), and the dashboard
  flags its requests *From the history*.
- In Claude Code, what the screen shows of tool calls carries the real values everywhere: a folded
  group of calls while it runs, and what a call printed, besides the call itself.
- A CLAUDE.md that holds secrets or other people's data is named when a Claude Code session starts,
  and in `latet doctor`, by file, line and type: Claude Code's auto mode reviewer gets that file
  unmasked, so Latet stops its reviews.
- A connection string keeps all but its credentials: only `Password=`, `AccountKey=` and the like,
  or the password of its URL, are masked, and a placeholder there is left alone
  (`Password={{password}};`). The whole string was a secret before.
- The daemon runs in a folder of its own. Started from a project, it held that folder, and Windows
  would not let you rename or delete the folder while the daemon ran.
- The local reviewer in the dashboard and on the command line.
  - **Rules** → **Reviewers** → **Local reviewer**: its server and model, what it reads before a
    text leaves, how long a request may wait, what happens when it cannot answer, what it masks by
    itself, and *Try it* (the server reads a sample with invented values, and you see what it found
    and how fast).
  - A project's rules set how much it reads there.
  - An exchange lists what the reviewer said of each block: what it masked, and what it only
    suggested, with *Always mask* and *Not sensitive*. **Live** says when it found values in a text
    already sent.
  - *Draft from a description* writes a recognizer with the reviewer's model, added only when its
    examples pass.
  - `latet llm status` and `latet llm test [FILE]` (categories and positions, never values);
    `latet config path` prints where config.yaml is.
- The local reviewer (`llm_review`, off until you turn it on). A language model on your own
  OpenAI-compatible server (llama.cpp, Ollama, LM Studio), on this machine only, reads everything the
  model did not write before it leaves: your prompts and attachments, its instructions, and what its
  tools fetch. It sees Latet's replacements as placeholders, and masks the people, addresses,
  contacts, health and money details and secrets it finds; other categories are reported. It can add
  to what is masked, never take anything away.
  - A text reviewed once is not read again, also after a restart: its answer is kept sealed in the
    vault.
  - By default a request waits for its review as long as it takes, and is stopped when the reviewer
    cannot answer. `on_failure: send` sends it masked by the detectors alone instead, and
    `budget_ms` caps the wait. In Claude Code, a prompt it stops is not sent and a tool output it
    could not read is withheld.
  - `block: true` lets it stop a text that must not leave even masked.
  - Per project, `llm_review: off`, `background` or `inline` (a repository file can only raise it).
    `latet doctor` checks its server.
- The domain of an email address (not a mail provider's) is masked wherever it appears in the same
  text, as it already was in every later one, so a text is masked the same way from its first
  sending on. The docs explain why surrogates stay the same over time.
- Production data. Query results, API answers and logs an agent reads are read by their structure:
  psql, CSV, TSV, markdown and HTML tables, a browser's accessibility snapshot, `key=value` pairs
  and JSON value by value with its path.
  - Columns and keys named like a secret (`password_hash`, `api_key`, `reset_token`) are always
    masked, even with the name only in a table's header.
  - **Strict data mode** (`data: strict`, globally or in a project) masks every value of a tool's
    output, column and key names aside, with consistent fakes that keep dates and numbers valid; a
    query written with a fake runs with the real value. Such a value is masked in its structure
    only, and the tools that read files are left alone; `data_tools` limits it to some tools.
  - **Field rules** (`fields:`) mask a column or a JSON path as a type of your own, or keep it in
    clear in strict data mode. In the dashboard, a value strict data mode masked offers *Don't mask*
    its column *in this project*, with a hint for ids, dates, states and counts.
  - **The dump guard** (`dump_guard: N`) withholds a tool output with more than N personal values,
    and tells the model to ask for fewer rows; the exchange is marked *Withheld*.
  - `images: block` stops requests carrying images or PDFs, in a project too, without the max
    profile.

  Every request now says which tool each output comes from (the Claude Code plugin names it too).
- Projects in the dashboard. The **Rules** page has a selector at the top: everything, or one
  project. For a project it shows:
  - its protection (on, secrets only, off);
  - what applies there, and what its files say but cannot apply;
  - an editor for its `latet.yaml` (only what adds protection, with *Suggest recognizers* from
    the project's files);
  - one for your own settings for it.

  **Live** filters by project, and an exchange links to its project and says which of the project's
  settings a rule comes from.
- Settings for one project. A `latet.yaml` in a repository adds the project's own terms,
  recognizers, countries and stricter profile and policies, shared with everyone who works on it; it
  can never turn protection down, and what it says beyond that is ignored and reported. Your own
  settings for a project, in config.yaml under `projects:`, may also loosen it, or turn Latet off
  there (`latet project off`). A session belongs to the project of its folder: the Claude Code
  plugin names it, and Codex and OpenCode name it in their requests. New commands: `latet project
  init`, `show`, `check`, `off` and `on`; `latet rules add|list|remove` take `--repo` and
  `--project`; `latet config schema --project`. The name model is loaded once for every project.
- Every masked value in the dashboard shows the part of Latet that found it (secrets, personal
  data, ID numbers, your identity, your terms, your recognizers, the name model), the rule, and how
  it was found in that text: by a detector, as a value already in the vault, masked by the Claude
  Code plugin, or restored in the answer. The vault keeps the rule of each value's first sighting,
  so Claude Code requests show it too, where they said only *plugin* before. Each exchange counts
  its values by module.
- A password named only `pass` (`SMTP_PASS`, `adminPass`), or followed by a comment on the same
  line, is masked.
- A container image, `ghcr.io/latet-ai/latet` (amd64 and arm64), with the daemon, the dashboard
  and the runtime of the name model, and a `compose.yaml` that publishes it on `127.0.0.1` only,
  read-only and without privileges. `latet agents print` shows how to point each agent at it,
  `latet agents merge` writes an agent's settings file without printing the token, and
  `latet identity set` gives it your identity. The Claude Code plugin does not start a daemon of
  its own with `LATET_AUTOSTART=0`, and warns when the plugin and the daemon versions differ.
- `latet rules suggest <folder>` finds the code-like values no rule covers, on this machine, and
  prints their shapes (`AA-999999`), counts, files, likely check digits and labels, never a value;
  `--yaml` drafts recognizers with examples invented from the shapes.
- The dashboard's **Rules** page edits custom recognizers: a form for each, with *Try it* on a
  text of your own, the result of every example and the matches in ordinary code. Values found by a
  recognizer are named *Custom recognizer <name>*, with a link to it.
- Custom recognizers (`recognizers:` in config.yaml): your own formats, each a pattern with
  optional check digits and keywords, tested on every load against invented examples and against
  ordinary code (a rule that fires all over it is refused). A broken one is turned off and reported,
  and kept in the file as written. `latet rules test`, `add`, `list` and `remove`;
  `latet config schema` and `validate`, with the JSON Schema published for editors; a guide for
  AI agents, `llms-rules.md`.
- National ID and tax numbers of 14 countries: Belgium, Canada, Finland, France, Germany, Italy,
  the Netherlands, Poland, Portugal, Spain, Sweden, Switzerland, the United Kingdom and the United
  States. Each is confirmed by its check digits, and by a keyword nearby where the number alone
  could be anything; fakes get valid check digits. `id_regions` chooses the countries (`IT`, `US`,
  `GB` by default, so existing settings keep the codice fiscale); `latet global-install` suggests
  your own, and the
  `max` profile takes every country. The dashboard's **Rules** page groups the types by country.
- VAT numbers of 30 European countries (the EU, Northern Ireland, the United Kingdom, Switzerland
  and Norway), with their country prefix and check digits, in every profile that masks personal
  data. The Italian partita IVA keeps its own type.
- `auto_mode_review` chooses detail by detail what Claude Code's auto mode reviewer may receive:
  your user name, your user folder in paths, your host name, your git author. `block` and
  `allow-identity` still work, and stay as they are in `config.yaml`. With
  `user_name: surrogate`, Claude Code is given your user name's surrogate, so the reviewer sees the
  same fake name as the model. The dashboard's **Rules** page has a switch for each detail, and a
  stopped review says which details stopped it and the setting that lets them through.
- A short user name in the reviewer's *User identity* line is now caught, and your git author's
  email no longer stops a review that lets the git author through.
- The OS user name is read from the operating system, not from `USERNAME` or `USER`, which a
  process can change.
- Port 5283 with a fallback: when another program or Windows holds it, `latet start` says so at
  once, and `latet global-install` moves Latet to the first free port from 5284 to 6699 and points the
  agents at it (`--port` picks one). `latet doctor` checks the port on every system.
- The Claude Code plugin no longer holds a session back while it starts the daemon (it used to be
  able to outlast Claude Code's 10-second hook budget).
- Optional local detection of names and street addresses: `latet[ner]`, then
  `latet ner install` downloads a multilingual model (Italian included) that runs on your CPU.
  Pinned revision, checked hashes, and no network access besides that download.
- The `max` profile no longer sends requests that carry images or PDFs.
- `latet reload` applies `config.yaml` edits to the running daemon.
- Claude Code's auto mode reviewer is recognized. Its requests carry your OS user name and paths,
  which no plugin can mask: `auto_mode_review` stops them (the default) or lets only those details
  through, so auto mode keeps working. Secrets and personal data are never let through.
- Masking and checks run on their own threads, so a long block never stalls other agents' streams;
  the Claude Code plugin has a thread of its own.
- Requests stopped by the Claude Code plugin's final check appear in the dashboard too.
- A request blocked by the daemon keeps blocking when the conversation sends it again (it used to
  pass on the second try).
- One-line installers for macOS and Linux (`install.sh`) and Windows (`install.ps1`): they install
  uv if it is missing, then Latet with `uv tool install`, and change nothing else. CI runs them on
  all three systems.
- A release workflow: the wheel ships the built dashboard, and a GitHub release carries it, with
  build provenance attestations and a CycloneDX SBOM; PyPI gets it too, by trusted publishing.
- The CLI, configuration and detectors reference pages are generated from the code, and CI checks
  that they are up to date.

### Milestone M3: dashboard (done)

- `latet dashboard`: a local web page, opened with a one-time login link. It shows every exchange
  live, each request block by block (the original next to what was sent), sessions, the vault, the
  rules, a playground, the agent integrations and usage stats.
- Rules changed in the dashboard apply at once, without a restart.
- One-click actions on a masked value: allow it, or always mask it.
- The history is encrypted at rest and kept 14 days by default; `history: metadata` or `off` keeps
  less.

### Milestone M2: agents and operations (done)

- The Claude Code plugin: masking inside Claude Code before requests are signed, restoring for local
  tools and on screen, and a final check of every request.
- The local engine bridge the plugin talks to, protected by a token.
- `latet global-install`, `doctor`, `agents apply`, `agents revert`, `agents status`, `service install`,
  `service uninstall`, `off` and `upgrade`.
- Wrappers that leave the agents' configuration alone: `latet claude`, `latet codex`,
  `latet opencode` and `latet run`, plus `latet env`.
- Agent integrations that back up every file they touch and can put it back byte for byte.
- Start at login on Windows, macOS and Linux, without administrator rights.
- Tested live with Claude Code on a subscription and with the Codex CLI signed in with ChatGPT.

### Milestone M1: engine and gateway mode (done)

- Detection: the gitleaks ruleset on RE2; structural secret detectors (sensitive assignments,
  private keys, credentials in URLs, JWTs, bearer tokens); validated personal-data recognizers
  (email, phone, IBAN, card, codice fiscale, partita IVA, IP address, Bitcoin address); custom
  terms; this machine's identity; known values.
- Deterministic, format-preserving surrogates and an encrypted local vault.
- Gateway mode: masking requests and restoring responses for Anthropic Messages, Chat Completions
  and the Responses API, over HTTP, SSE and WebSocket, compressed bodies included. Masked history
  stays byte-stable across turns.
- Verify-only handling of Claude Code traffic: forwarded unchanged, or blocked when a sensitive
  value would leave in clear.
- Leak-canary end-to-end tests, property tests and a false-positive budget on public code, in CI.

### Milestone M0: spike (done)

- Client-mode spike in the Claude Code CLI: a plugin swaps a fixed canary value for a surrogate
  before the request is built and signed, and restores it in tool-call arguments and in the
  terminal.
- Local gateway skeleton: HTTP, streaming and WebSocket forwarding to Anthropic, OpenAI, ChatGPT
  (Codex) and OpenRouter, listening on `127.0.0.1:5283` only.
- Gateway hardening: `Host` allowlist against DNS rebinding, refusal of browser-originated
  requests, credential headers never logged, upstream TLS verified against the operating system's
  certificate store.
- Optional raw capture of exchanges to a local directory, for debugging.
