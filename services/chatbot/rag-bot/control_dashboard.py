"""Local-only server controls, Expo QR, and redacted logs; no idle polling."""
import streamlit as st
from service_controller import ServiceController

st.set_page_config(page_title='Boses Bantay controls',page_icon='🎛️',layout='wide')

@st.cache_resource
def get_controller():return ServiceController()

controller=get_controller()
st.title('Boses Bantay')
st.caption('LOCAL SERVER CONTROLS · Start or stop only the services you need.')
st.info('Each server is independent. The control panel stays open when you stop the servers.')


def action(function):
    try:
        with st.spinner('Updating services…'):result=function()
        st.session_state.control_notice='\n'.join(result) if isinstance(result,list) else result
        st.session_state.control_error=False
    except Exception as error:
        st.session_state.control_notice=str(error);st.session_state.control_error=True
        try:controller.record_event('panel','ERROR '+str(error))
        except Exception:pass
    st.rerun()


@st.cache_data(show_spinner=False)
def qr_picture(url):return controller.expo_qr(url)


@st.fragment
def log_panel(services):
    st.subheader('Server logs')
    st.caption('All available output streams, grouped by server. Refresh when needed—no automatic page flashing.')
    filters,limit,refresh=st.columns([2,2,1])
    level=filters.selectbox('Log level',['all','errors','warnings'],format_func=lambda x:{'all':'All output','errors':'Errors + context','warnings':'Warnings + context'}[x],key='log-level')
    lines=limit.selectbox('Lines per log file',[100,250,500,1000],index=1,key='log-lines')
    refresh.button('Refresh logs',key='refresh-logs',width='stretch')
    search=st.text_input('Search logs',placeholder='Search an error, route, request ID, or keyword…',key='log-search')
    verbose=st.checkbox('Include Metro bundle-progress events',value=False,key='log-verbose')
    choices=[(s.id,s.title) for s in services]+[('panel','Control panel')]
    records={}
    for key,title in choices:
        try:records[key]=controller.logs(key,lines=lines,level=level,search=search,verbose=verbose)
        except Exception:records[key]={'text':'This log could not be read. The service controls are still available.','files':[],'errors':0,'warnings':0}
    tabs=st.tabs([title for _,title in choices]+['All servers'])
    for tab,(key,title) in zip(tabs,choices):
        with tab:
            record=records[key]
            st.caption(f"{len(record['files'])} log files · {record['errors']} error lines · {record['warnings']} warning lines in the loaded tail")
            if record['files']:st.caption('Sources: '+', '.join(record['files']))
            st.code(record['text'],language='text',height=400)
            st.download_button('Download displayed logs',record['text'],file_name=f'boses-{key}.log',mime='text/plain',key='download-'+key)
    with tabs[-1]:
        combined='\n\n'.join('=== '+title+' ===\n'+records[key]['text'] for key,title in choices)
        st.code(combined,language='text',height=450)
        st.download_button('Download all displayed logs',combined,file_name='boses-all-servers.log',mime='text/plain',key='download-all-logs')
    st.caption('Configured keys and Expo environment values are hidden. Older console-only output cannot be recovered; restart a service from this panel to capture its new output.')


def controls():
    try:
        services=controller.services();snapshot=controller.snapshot()
        states={s.id:controller.status(s,snapshot) for s in services}
    except Exception as error:
        st.error(str(error));return

    st.subheader('Quick service controls')
    st.caption('Start or stop a service individually, or use the bulk controls. Stop all leaves this dashboard open.')
    left,right,refresh=st.columns([2,2,1])
    all_running=all(states[s.id]['running'] for s in services)
    any_running=any(state['running'] for state in states.values())
    if left.button('▶  Start all',key='start-all',width='stretch',type='primary',disabled=all_running):
        action(controller.start_all)
    if right.button('■  Stop all',key='stop-all',width='stretch',disabled=not any_running):
        action(controller.stop_all)
    if refresh.button('Refresh',key='refresh',width='stretch'):
        st.rerun()

    quick_columns=st.columns(len(services))
    for column,service in zip(quick_columns,services):
        state=states[service.id]
        with column:
            with st.container(border=True):
                st.markdown(f'**{service.title}**')
                if state['label']=='Running':
                    st.markdown(':green[Running]')
                elif state['running']:
                    st.markdown(':orange[Starting]')
                elif state['label']=='Stopped':
                    st.markdown(':gray[Stopped]')
                else:
                    st.markdown(':red[Port in use]')
                st.caption(service.description)
                st.caption(f'Port {service.port}')
                if service.id=='ngrok':
                    st.caption('Website status + mobile voice tunnel')
                if state['running']:
                    if st.button('Stop',key='quick-stop-'+service.id,width='stretch'):
                        action(lambda sid=service.id:controller.stop(sid))
                elif state['label']=='Stopped' and service.id=='ngrok' and not controller.ngrok_binary():
                    st.link_button('Install ngrok', 'https://ngrok.com/downloads/windows', width='stretch')
                elif state['label']=='Stopped':
                    if st.button('Start',key='quick-start-'+service.id,width='stretch',type='primary'):
                        action(lambda sid=service.id:controller.start(sid))
                else:
                    st.button('Unavailable',key='quick-disabled-'+service.id,width='stretch',disabled=True)

    with st.expander('Setup checklist and website connection',expanded=False):
        checks=controller.setup_checks()
        ready=sum(item['ready'] for item in checks)
        st.markdown(f'**Setup checks · {ready} of {len(checks)} ready**')
        check_columns=st.columns(2)
        for index,item in enumerate(checks):
            with check_columns[index%2]:
                mark='Ready' if item['ready'] else 'Needs setup'
                (st.success if item['ready'] else st.warning)(f"**{item['name']} · {mark}**\n\n{item['detail']}")
        st.markdown('#### Read-only website status')
        endpoint=controller.ngrok_public_url()
        left,right=st.columns([1,1])
        with left:
            st.markdown('**Status endpoint**')
            st.code((endpoint+'/status') if endpoint else 'Start the ngrok tunnel to create the endpoint.',language=None)
        with right:
            st.markdown('**Connection**')
            st.caption('No connection key. The website reads service health only; all start and stop controls remain in this local app.')
            if endpoint:
                st.code(endpoint+'/status',language=None)
        st.caption('To connect over the internet, authenticate ngrok locally, then start the Ngrok tunnel card. Its account HTTPS domain is selected automatically and saved to the shared environment file.')
        if not controller.ngrok_binary():
            st.link_button('Download ngrok for Windows','https://ngrok.com/downloads/windows')
        elif not controller.ngrok_authenticated():
            st.code('ngrok config add-authtoken <token from your ngrok dashboard>',language='powershell')
            st.caption('Run this on the laptop in Command Prompt. Do not paste the token into the website or chat.')

    if st.session_state.get('control_notice'):
        if st.session_state.get('control_error'):st.error(st.session_state.control_notice)
        else:st.success(st.session_state.control_notice)
    st.caption('Select Refresh to update status after a service starts. Stopping a service interrupts active requests.')

    with st.container(border=True):
        st.subheader('Scan to open the Expo project')
        try:connection=controller.expo_info(snapshot)
        except Exception:connection={'ready':False,'message':'Expo connection details are not ready. Check its logs below and click Refresh.'}
        if connection['ready']:
            image,details=st.columns([1,3])
            with image:
                try:st.image(qr_picture(connection['url']),width=264)
                except Exception as error:st.warning(str(error))
            with details:
                st.markdown('**Scan this QR code using Expo Go on your phone.**')
                st.caption('Keep your phone and laptop on the same Wi-Fi. You can also copy this link into Expo Go.')
                st.code(connection['url'],language=None)
                st.caption(f"Live Expo port: {connection['port']}"+(f" · SDK {connection['sdk']}" if connection.get('sdk') else ''))
                st.link_button('Open Expo project page',connection['web_url'])
        else:st.info(connection['message'])

    log_panel(services)

controls()