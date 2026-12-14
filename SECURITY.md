# Security

If you find a security problem in this project, please report it privately: open the repository's **Security** tab
and choose **Report a vulnerability**. That reaches the maintainer without making the details public.

Please do not open a public issue for a vulnerability. Ordinary bugs and questions are welcome as issues.

The scripts here run local servers bound for use on your own machine (`scripts/view.sh` on port 8765, GraphHopper on
8989, tileserver-gl on 8080). They have no authentication. Do not expose them to the internet as they are.
