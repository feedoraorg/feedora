# SPDX-License-Identifier: AGPL-3.0-only

import warnings

# Importing trafilatura makes urllib3 warn that its SOCKS support, which Feedora
# never uses, lacks a dependency. Without this, it is the first line of the log
# and of every command.
warnings.filterwarnings("ignore", message="SOCKS support in urllib3")
