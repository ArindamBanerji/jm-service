// Seed this version's CSV through the current project import and verification API.
const path = require('node:path');
const { main } = require('./dlj_seed_project');

main(path.join(__dirname, 'dlj_seed_labels_v3.csv')).catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
