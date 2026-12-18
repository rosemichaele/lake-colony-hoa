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

1. **Load the addresses.** Someone with server access runs this once:

   ```bash
   python manage.py import_properties lake_colony_properties.csv
   ```

   The file comes from Cobb County's public parcel records. Running it again is safe: homes already on file are
   skipped, and any missing parcel IDs are filled in.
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

## Roles

When residents sign up they choose **Owner**, **Tenant** or **Household member**. The role is for the board's
information only; every resident sees the same pages. You can change it on the property or user page.

## Updating the address list

Cobb County updates its parcel records every August. To add new homes, a developer re-runs the county query and then
`import_properties` with the new file. Existing homes, codes and residents aren't changed.
