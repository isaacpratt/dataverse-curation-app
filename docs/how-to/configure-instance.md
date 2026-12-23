---
page_type: how-to
tgdp_template: How-to
audience: curator
---

# Configure a Dataverse instance

Use Settings to tell Dataverse Docent which [Dataverse instance](../reference/glossary.md) to read and where to keep local files. For the meaning of every setting, see the [configuration reference](../reference/configuration.md).

## Steps

1. Open the top-nav **Settings** page, or press `Ctrl+,`.

2. On the **Connection** tab, set **Dataverse preset** to **Borealis Demo — demo.borealisdata.ca** for `https://demo.borealisdata.ca`, or **Custom…** to enter your own. The **Base URL** field stays editable after you choose a preset, and any custom URL can be saved as a named preset (base URL plus collection alias — the API token itself always stays in the credential store per URL, never in `config.json`). The built-in presets are **Borealis Demo** (`https://demo.borealisdata.ca`) and **Borealis** (`https://borealisdata.ca`).

3. In the [API token](../reference/glossary.md) field, paste a Dataverse API token. Create one from your Dataverse account page (**API Token** → **Create Token**); it needs read access to the target collection or dataset — a curator or collection role, since Dataverse grants draft access only inside a dataset's curation scope. The app needs the token to read drafts and in-review datasets and keeps it securely for the next connection; without one, dashboard refreshes and dataset loads are refused until a token is configured.

4. In the [collection alias](../reference/glossary.md) field, enter the short name of a collection, or leave it empty for the whole repository. On the Borealis demo the root alias is `dv`; the values `root` and `:root` are also treated as empty. A bad alias makes the connection test report "The Dataverse URL or collection looks wrong (404). Check the Base URL and collection alias in Settings (Ctrl+,)." Try an empty alias for the whole repository.

5. In the [Workspace](../reference/glossary.md) field, enter the local folder where Dataverse Docent keeps staged files and records.

6. Select **Check connection** and wait for the result. When the connection is accepted, you see who you are signed in as and the instance version. A missing token, a rejected token, and an unreachable host each show their own message with what to do next.

7. Settings save automatically as you edit — there is no **Save** button. The status line under the card reports the last save; an invalid Base URL is reported there and blocks leaving Settings until it is fixed, as does a URL/token pair that **Check connection** reported as rejected. The dashboard reloads with the new instance and collection.

8. To switch instances later, open **Settings** (`Ctrl+,`) again and choose another preset or edit the fields; the change is written as you go. The last choice is remembered: an installed build keeps `config.json` in `%APPDATA%\Dataverse Docent\`, a portable build creates it in the portable folder's root (the executable's parent), and a source run uses the working directory.
