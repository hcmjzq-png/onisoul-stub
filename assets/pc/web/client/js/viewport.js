/* QtWebKit 4 / ES3: the plugin is always measured in viewport pixels. */
var oniViewport = (function () {
    var suspended = false;
    function size() {
        var root = document.documentElement, body = document.body;
        return { width: window.innerWidth || root.clientWidth || (body && body.clientWidth) || 1280,
                 height: window.innerHeight || root.clientHeight || (body && body.clientHeight) || 720 };
    }
    function fit() {
        var s = size(), player = document.getElementById('unityPlayer');
        if (!player) { return s; }
        var content = player.parentNode, tags = ['object', 'embed'], i, j, nodes;
        content.style.width = player.style.width = s.width + 'px';
        content.style.height = player.style.height = s.height + 'px';
        for (i = 0; i < tags.length; i++) {
            nodes = player.getElementsByTagName(tags[i]);
            for (j = 0; j < nodes.length; j++) {
                nodes[j].width = suspended ? 1 : s.width;
                nodes[j].height = suspended ? 1 : s.height;
                nodes[j].style.width = (suspended ? 1 : s.width) + 'px';
                nodes[j].style.height = (suspended ? 1 : s.height) + 'px';
            }
        }
        return s;
    }
    function suspend(value) { suspended = value; fit(); }
    if (window.addEventListener) {
        window.addEventListener('resize', fit, false);
        window.addEventListener('load', fit, false);
    } else if (window.attachEvent) {
        window.attachEvent('onresize', fit);
        window.attachEvent('onload', fit);
    }
    return { size: size, fit: fit, suspend: suspend };
}());
