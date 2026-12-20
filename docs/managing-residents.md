# Managing properties and residents

This guide is for board members who manage resident accounts in the admin site. You'll also find it in the admin
site itself: open **Properties** and click **How to manage residents** at the top right.

## How it works

- **Properties** are the homes in Lake Colony. Each one has an address, a lot number, a Cobb County parcel ID and a
  **household code**.
- **Residents** are the people who have accounts on the site. Every resident account is linked to one property.
- **Household codes** let residents create their own accounts. The HOA mails each home a letter with its code. Anyone
  living there goes to the site's **Create an account** page and enters their address, the code, their name and an
  email address. Their new account is linked to that home automatically.

A code belongs to the home, not to a person. Everyone in a household uses the same code, and each person makes their
own account, up to **6 accounts per home**. Each account needs its own email address: two accounts can't share
one. The code is only checked when someone signs up. After that, residents sign in with their own username and
password, so changing a code never locks anyone out.

Codes are 8 letters and numbers, printed like `ABCD-EFGH`. They leave out characters that are easy to confuse (0
and O, 1 and I and L). When residents type a code, dashes, spaces and capital letters don't matter.

## Where things are in the admin site

| To... | Go to |
| --- | --- |
| See every home, its code and how many people have accounts | **Community → Properties** |
| See who lives at a home | Open the property. Its residents are listed at the bottom. |
| Find a person's account, change their password, or deactivate them | **Authentication and Authorization → Users** |
| See which home a user belongs to | The **Property** column in Users, or the **Resident** section on the user's page |

On the Properties list, **Current accounts** counts only residents who still live at the home and whose accounts
are active.

## First-time setup

1. **Load the addresses.** In Properties, click **Check county records** at the top right and then **Import
   selected**. The addresses come from Cobb County's public parcel records (see
   [Updating the address list](#updating-the-address-list)).
2. **Review the flagged homes.** Some properties have notes from the county data, such as possible vacant lots and
   homes on Little Willeo Rd whose HOA membership should be confirmed. For any home that isn't part of the HOA, open
   it, uncheck **Active** and save. Inactive homes can't be used to sign up and don't get letters.
3. **Print the letters.** In Properties, select the homes (the checkbox at the top of the list selects every home on
   the page), choose **Print signup letters for selected properties** from the **Action** menu, and click **Go**. A
   printable page opens with one letter per home. Use the **Print** button, or your browser's print command.
4. **Mail or deliver the letters.**

## Common tasks

### Someone new joins a household

Nothing to do. They use the household's existing code to make their own account.

### A home is sold or has new tenants

Use **Move out**:

1. In **Properties**, check the home (or several homes).
2. Choose **Move out: deactivate current residents and issue new codes** from the **Action** menu and click **Go**.
3. A confirmation page lists every account that will be deactivated. Check it, then click **Yes, move them out**.
4. The new signup letter opens. Print it for the new household.

What Move out does:

- Marks every resident at the home as **moved out**, with today's date, including anyone whose account was already
  inactive. The record is kept, so the property still shows who used to live there.
- **Deactivates** their accounts: they can no longer sign in. Their discussion posts stay on the site.
- Replaces the home's household code, so the old household can't make new accounts with the code they still have.

**Staff accounts are never deactivated by Move out.** If a board member or other admin user lived at the home, they're
marked moved out but stay active, so nobody loses admin access by accident. The page tells you when this happens. If
they shouldn't have access any more, deactivate them yourself in Users.

If the previous owner is moving to another home in Lake Colony, they can make a new account with that home's code.
Or you can reactivate their old account and link it to the new home (see below).

### Undo a move-out done by mistake

1. Open the property and find the resident in the list at the bottom. Clear their **Moved out** date and save.
2. In **Users**, open each of their accounts, check **Active** and save.

The home keeps its new code. If the household needs it, print a new letter with **Print signup letters**.

### A household lost its letter

Print a new one: select the home in Properties and use **Print signup letters for selected properties**. The code
stays the same.

### A code was shared outside the household

Select the home and use **Generate new signup codes for selected properties**, then print a new letter for the
household. The old code stops working right away. Existing accounts aren't affected.

### Link an existing account to a home

Open the user in **Users**. In the **Resident** section at the bottom, choose the **Property** and **Role**, and save.
Start typing the street or house number to search for the property.

### A resident forgot their password

Open the user in **Users** and use the password form link under **Password** to set a temporary password. Tell the
resident what it is, and ask them to change it with **Change password** in the resident portal.

### A home has reached the 6-account limit

Residents see a message asking them to contact the HOA. Open the property and look at its residents. If some of them
no longer live there, set their **Moved out** date and deactivate their accounts in Users; moved-out and inactive
accounts don't count toward the limit. If the household really needs more accounts, a developer can raise the limit
(`MAX_ACCOUNTS_PER_PROPERTY` in `community/models.py`).

### A home isn't part of the HOA

Open the property, uncheck **Active** and save. It disappears from the street list on the signup page, its code stops
working, and letters aren't printed for it. Existing accounts linked to it keep working; use Move out if they should
lose access.

### A resident asks about their data, or a post breaks the guidelines

The site's **Privacy & guidelines** page (linked in the footer of every page and on the signup form) tells residents
what the site collects, who can see it, and the rules for discussions. It promises them a few things the board
handles by hand:

- **Correcting details or closing an account.** Edit the user in **Users**, or untick **Active** to close the
  account. Closing an account keeps their details and posts.
- **Hiding a resident's posts.** Open **Community → Topics** or **Replies**, select the posts and choose **Hide
  selected items from residents** from the **Action** menu. Hidden posts, including ones residents "delete"
  themselves, are still stored and can be shown again.
- **Erasing data for good.** If a resident asks for their data to be erased, delete their posts with **Delete
  selected** in Topics or Replies, then delete their user in **Users**. Deleting a topic also deletes its replies.
  Posts you keep are shown as "Former resident". Copies stay in the nightly backups until they're pruned after 30
  days.
- **Moderation.** To take down a post that breaks the guidelines, hide it the same way. To stop new replies on a
  topic, open it and tick **Is locked**. To suspend someone, untick **Active** on their user.

The page's wording lives in the site's code, so ask a developer to change it
(`community/templates/community/site_policies.html`).

## Roles

When residents sign up they choose **Owner**, **Tenant** or **Household member**. The role is for the board's
information only; every resident sees the same pages. You can change it on the property or user page.

## Updating the address list

Cobb County updates its parcel records every August. Lake Colony is subdivision 1442 in the county's records, and
the site can compare that list with the properties on file:

1. In Properties, click **Check county records** at the top right. The site fetches the county's list; nothing is
   changed yet.
2. Review the page. It shows:
   - **New homes**: in the county's list but not on file. Notes flag possible vacant lots (no building value in the
     county records) and homes on Little Willeo Rd whose HOA membership should be confirmed.
   - **Parcel IDs to fill in**: homes on file that are missing their county parcel ID.
   - **Check by hand**: the county's address and parcel ID don't match what's on file, for example after a street
     name change. These are never imported; open the property and correct it if the county is right.
   - **On file but not in the county's list**: for information only.
3. Clear the checkbox on anything you don't want, then click **Import selected**. New homes are added as active
   properties with new household codes. Existing homes, codes and residents aren't changed, apart from filling in a
   missing parcel ID.
4. Review the new homes' notes as in [First-time setup](#first-time-setup), then print their letters.

The review is good for an hour; after that, check the county records again. If the county's server can't be reached,
try again later.

Developers can do the same from the command line: `python manage.py fetch_properties lake_colony_properties.csv`
writes the county's list as a CSV, and `python manage.py import_properties lake_colony_properties.csv` loads it.
